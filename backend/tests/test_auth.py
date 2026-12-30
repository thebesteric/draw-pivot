"""用独立测试数据库验证会话。外层事务在用例结束时回滚。"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.api.v1.auth import COOKIE
from backend.core.config import get_settings
from backend.core.security import passwords, token_digest
from backend.main import app
from backend.storage.database import create_engine, get_db
from backend.storage.schema import Session, User
from backend.storage.sync import init_db_schema


@pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS") != "1", reason="需要独立的 PostgreSQL 测试库"
)
def test_auth(monkeypatch):
    asyncio.run(check_auth(monkeypatch))


async def check_auth(monkeypatch):
    engine = create_engine(get_settings())
    try:
        await init_db_schema(engine)
        async with engine.connect() as conn:
            await conn.begin()
            sessions = async_sessionmaker(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            )

            async def test_db():
                async with sessions() as db:
                    yield db

            monkeypatch.setitem(app.dependency_overrides, get_db, test_db)
            username = uuid4().hex
            data = {"username": username, "password": "test-password"}
            await conn.execute(
                User.__table__.insert().values(
                    username=username, password_hash=passwords.hash(data["password"])
                )
            )
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="https://test/api/v1/auth/"
            ) as client:
                for wrong in ({"username": "missing"}, {"password": "wrong"}):
                    assert (
                        await client.post("login", json=data | wrong)
                    ).status_code == 401
                response = await client.post("login", json=data)
                assert response.status_code == 200
                assert UUID(response.json()["id"]).version == 7
                assert "HttpOnly" in response.headers["set-cookie"]
                token = client.cookies[COOKIE]
                audit = select(Session.created_by, Session.updated_by).where(
                    Session.token_hash == token_digest(token)
                )
                assert (await conn.execute(audit)).one() == (username, username)
                assert (await client.get("me")).json() == response.json()
                assert response.json()["username"] == username
                session_id = await conn.scalar(
                    select(Session.id).where(Session.token_hash == token_digest(token))
                )
                assert session_id.version == 7
                assert (await client.post("logout")).status_code == 204
                assert (await conn.execute(audit)).one() == (username, username)
                assert (
                    await client.get("me", headers={"Cookie": f"{COOKIE}={token}"})
                ).status_code == 401

                await client.post("login", json=data)
                await conn.execute(
                    update(Session)
                    .where(Session.token_hash == token_digest(client.cookies[COOKIE]))
                    .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
                )
                assert (await client.get("me")).status_code == 401
    finally:
        await engine.dispose()
