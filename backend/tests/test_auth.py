"""用独立测试数据库验证会话。外层事务在用例结束时回滚。"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.core.config import get_settings
from backend.core.security import passwords, token_digest
from backend.core.tokens import TokenService
from backend.main import app
from backend.storage.database import create_engine, get_db
from backend.storage.schema import Session, User
from backend.storage.sync import init_db_schema


@pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="需要独立的 PostgreSQL 测试库")
def test_auth(monkeypatch):
    """验证真实数据库上的登录、会话恢复、过期和退出行为。"""
    asyncio.run(check_auth(monkeypatch))


async def check_auth(monkeypatch):
    """在异步客户端中检查认证响应和会话持久化结果。"""
    engine = create_engine(get_settings())
    try:
        await init_db_schema(engine)
        async with engine.connect() as conn:
            await conn.begin()
            sessions = async_sessionmaker(conn, expire_on_commit=False, join_transaction_mode="create_savepoint")

            async def test_db():
                """为认证接口测试提供独立数据库会话。"""
                async with sessions() as db:
                    yield db

            monkeypatch.setitem(app.dependency_overrides, get_db, test_db)
            username = uuid4().hex
            data = {"username": username, "password": "test-password"}
            await conn.execute(
                User.__table__.insert().values(username=username, password_hash=passwords.hash(data["password"]))
            )
            async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test/api/v1/auth/") as client:
                for wrong in ({"username": "missing"}, {"password": "wrong"}):
                    assert (await client.post("login", json=data | wrong)).status_code == 401
                response = await client.post("login", json=data)
                assert response.status_code == 200
                login = response.json()["data"]
                profile = login["user"]
                assert UUID(profile["id"]).version == 7
                assert profile["username"] == username
                assert login["token_type"] == "Bearer"
                assert "set-cookie" not in response.headers
                assert response.headers["cache-control"] == "no-store"
                access, token = login["access_token"], login["refresh_token"]
                audit = select(
                    Session.created_by,
                    Session.updated_by,
                    Session.id,
                    Session.expires_at,
                ).where(Session.token_hash == token_digest(token))
                creator, editor, session_id, expires_at = (await conn.execute(audit)).one()
                assert (creator, editor) == (username, username)
                assert session_id.version == 7
                tokens = TokenService(get_settings())
                assert tokens.verify(access) == (UUID(profile["id"]), session_id)
                assert (await client.get("me", headers=bearer(access))).json()["data"] == profile

                # 仅接受请求头，拒绝旧 Cookie、查询参数、错误认证方式和令牌混用。
                for headers in (
                    {},
                    {"Cookie": f"draw_pivot_access={access}"},
                    {"Authorization": f"Basic {access}"},
                    bearer(token),
                ):
                    denied = await client.get("me", headers=headers)
                    assert denied.status_code == 401
                    assert denied.headers["www-authenticate"] == "Bearer"
                assert (await client.get("me", params={"access_token": access})).status_code == 401
                assert (await client.post("refresh", headers=bearer(access))).status_code == 401
                assert (await client.post("refresh", json={"refresh_token": token})).status_code == 401
                assert (await client.post("logout")).status_code == 401

                rotated = await client.post("refresh", headers=bearer(token))
                assert rotated.status_code == 200
                assert "set-cookie" not in rotated.headers
                assert rotated.headers["cache-control"] == "no-store"
                new_access = rotated.json()["data"]["access_token"]
                new_refresh = rotated.json()["data"]["refresh_token"]
                assert new_access != access and new_refresh != token
                assert datetime.fromisoformat(rotated.json()["data"]["refresh_expires_at"]) == expires_at
                assert (await client.post("refresh", headers=bearer(token))).status_code == 401
                assert (await client.get("me", headers=bearer(new_access))).json()["data"] == profile
                logout = await client.post("logout", headers=bearer(new_access))
                assert logout.json()["succeed"] is True and logout.json()["data"] is None
                assert logout.status_code == 200 and "set-cookie" not in logout.headers
                assert (await conn.scalar(select(Session.updated_by).where(Session.id == session_id))) == username
                for jwt_token in (access, new_access):
                    assert (await client.get("me", headers=bearer(jwt_token))).status_code == 401
                assert (await client.post("refresh", headers=bearer(new_refresh))).status_code == 401

                # 访问令牌过期或丢失后仍可用刷新令牌退出。
                pair = (await client.post("login", json=data)).json()["data"]
                assert (await client.post("logout", headers=bearer(pair["refresh_token"]))).status_code == 200
                assert (await client.get("me", headers=bearer(pair["access_token"]))).status_code == 401
                pair = (await client.post("login", json=data)).json()["data"]
                await conn.execute(
                    update(Session)
                    .where(Session.token_hash == token_digest(pair["refresh_token"]))
                    .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
                )
                assert (await client.get("me", headers=bearer(pair["access_token"]))).status_code == 401
                assert (await client.post("refresh", headers=bearer(pair["refresh_token"]))).status_code == 401
    finally:
        await engine.dispose()


def bearer(token: str) -> dict[str, str]:
    """构造测试请求头，避免客户端在用例之间隐式复用令牌。"""
    return {"Authorization": f"Bearer {token}"}
