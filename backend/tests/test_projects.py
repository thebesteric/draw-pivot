"""项目接口使用临时 PostgreSQL schema，每个请求都有独立连接和事务。"""

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.core.config import get_settings
from backend.main import app
from backend.schemas.project import ProjectCreate, ProjectUpdate
from backend.services.auth_service import AuthService
from backend.storage.database import create_engine, get_db
from backend.storage.schema import Base, Job, Project, ProjectMember, Question, Revision
from backend.storage.sync import init_db_schema

requires_db = pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="需要独立测试库")
PROJECTS = "/api/v1/projects"


def test_project_validation():
    """验证项目名称及更新参数的边界条件。"""
    assert ProjectCreate(name="  室内设计  ").name == "室内设计"
    for name in ("  ", "a" * 201, "a\x00b"):
        with pytest.raises(ValidationError):
            ProjectCreate(name=name)
    for data in ({}, {"name": None}, {"is_completed": "false"}, {"stage": "finalized"}):
        with pytest.raises(ValidationError):
            ProjectUpdate(expected_version=1, **data)


def test_auth_required_for_projects(monkeypatch):
    """验证未登录用户无法访问项目接口。"""
    monkeypatch.setattr("backend.main.init_db_schema", AsyncMock())
    monkeypatch.setattr("backend.main.initialize_resources", AsyncMock())
    monkeypatch.setattr("backend.main.initialize_fonts", AsyncMock())
    client = TestClient(app)
    path = f"{PROJECTS}/019114ac-781b-7d77-81de-16535741f0ea"
    with client as c:
        for response in (
            c.get(PROJECTS),
            c.get(path),
            c.get(path + "/events"),
            c.post(PROJECTS, json={"name": "A"}),
            c.patch(path, json={"expected_version": 1, "is_completed": True}),
        ):
            assert response.status_code == 401


@asynccontextmanager
async def project_api(monkeypatch):
    """在隔离的临时数据库模式中准备账号和接口客户端，结束时清理数据。"""
    schema = "projects_test_" + uuid4().hex
    engine = create_engine(get_settings())
    await init_db_schema(engine)
    engine = engine.execution_options(schema_translate_map={None: schema})
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def test_db():
        """为项目接口提供绑定测试表的独立数据库会话。"""
        async with sessions() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, test_db)
    try:
        async with engine.begin() as conn:
            await conn.execute(CreateSchema(schema))
            await conn.run_sync(Base.metadata.create_all)
        try:
            async with (
                AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as owner,
                AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as other,
            ):
                refresh_tokens = {}
                for client, name in ((owner, "owner"), (other, "other")):
                    async with sessions() as db:
                        await AuthService(db).create_user(name, "password-test")
                    logged_in = await client.post(
                        "/api/v1/auth/login",
                        json={"username": name, "password": "password-test"},
                    )
                    logged_in.raise_for_status()
                    tokens = logged_in.json()["data"]
                    client.headers["Authorization"] = f"Bearer {tokens['access_token']}"
                    refresh_tokens[name] = tokens["refresh_token"]
                yield owner, other, sessions, refresh_tokens["owner"]
        finally:
            async with engine.begin() as conn:
                await conn.execute(DropSchema(schema, cascade=True))
    finally:
        await engine.dispose()


@requires_db
def test_concurrent_refresh(monkeypatch):
    """验证同一刷新令牌并发使用时只有一个请求能成功。"""
    asyncio.run(check_refresh_race(monkeypatch))


async def check_refresh_race(monkeypatch):
    """使用真实独立事务竞争同一会话行，再确认成功一方仍可访问项目。"""
    async with project_api(monkeypatch) as (owner, _, _sessions, refresh):
        headers = {"Authorization": f"Bearer {refresh}"}
        results = await asyncio.gather(
            owner.post("/api/v1/auth/refresh", headers=headers),
            owner.post("/api/v1/auth/refresh", headers=headers),
        )
        assert sorted(r.status_code for r in results) == [200, 401]
        pair = next(r.json()["data"] for r in results if r.status_code == 200)
        owner.headers["Authorization"] = f"Bearer {pair['access_token']}"
        assert (await owner.get(PROJECTS)).status_code == 200


@requires_db
def test_private_projects_and_members(monkeypatch):
    """验证私有项目隔离和成员的不同访问权限。"""
    asyncio.run(check_access(monkeypatch))


async def check_access(monkeypatch):
    """用不同账号检查列表筛选、项目可见性及写入权限。"""
    async with project_api(monkeypatch) as (owner, other, sessions, _):
        for _ in range(2):
            assert (await owner.get(PROJECTS)).json()["data"]["total"] == 0
        assert (await owner.post(PROJECTS, json={"name": "  "})).status_code == 422
        created = await owner.post(PROJECTS, json={"name": "  Loft_100%  "})
        assert created.status_code == 201, created.text
        assert created.json()["succeed"] is True
        assert created.json()["code"] == created.json()["http_status"] == 201
        project = created.json()["data"]
        assert project["name"] == "Loft_100%"
        assert project["version"] == 1 and not project["is_completed"]
        assert project["stage"] == "awaiting_upload" and project["can_edit"]
        path = f"{PROJECTS}/{project['id']}"
        assert (await owner.post(PROJECTS, json={"name": "Loft A"})).status_code == 201
        result = (await owner.get(PROJECTS, params={"q": "loft", "page_size": 1, "page": 2})).json()["data"]
        assert result["total"] == 2 and result["items"][0]["id"] == project["id"]
        for q in ("_", "%"):
            assert (await owner.get(PROJECTS, params={"q": q})).json()["data"]["total"] == 1
        assert (await owner.get(PROJECTS, params={"page_size": 101})).status_code == 422
        assert (await other.get(PROJECTS)).json()["data"]["total"] == 0
        assert (await other.get(path)).status_code == 404
        assert (await other.get(path + "/events")).status_code == 404
        change = {"expected_version": 1, "name": "更新名称"}
        assert (await other.patch(path, json=change)).status_code == 404

        other_id = UUID((await other.get("/api/v1/auth/me")).json()["data"]["id"])
        async with sessions.begin() as db:
            member = ProjectMember(project_id=UUID(project["id"]), user_id=other_id, role="viewer")
            db.add(member)
        assert not (await other.get(path)).json()["data"]["can_edit"]
        assert (await other.patch(path, json=change)).status_code == 403
        async with sessions.begin() as db:
            await db.execute(update(ProjectMember).where(ProjectMember.id == member.id).values(role="editor"))
        assert (await other.patch(path, json=change)).json()["data"]["version"] == 2
        assert (await owner.get(path)).json()["data"]["name"] == "更新名称"
        assert (await other.get(PROJECTS)).json()["data"]["total"] == 1
        assert (await owner.get(path + "/events")).json()["data"]["total"] == 0


@requires_db
def test_album_filters(monkeypatch):
    """图册统计不受当前页限制，不能跨账号泄露待办或将只读项目分派给查看者。"""
    asyncio.run(check_album_filters(monkeypatch))


async def check_album_filters(monkeypatch):
    """组合阶段、名称、完成状态和分页，核实统计与待办的权限范围。"""
    async with project_api(monkeypatch) as (owner, other, sessions, _):
        item = (await owner.post(PROJECTS, json={"name": "庭院一期"})).json()["data"]
        await owner.post(PROJECTS, json={"name": "庭院二期"})
        viewer = UUID((await other.get("/api/v1/auth/me")).json()["data"]["id"])
        key = UUID(item["id"])
        async with sessions.begin() as db:
            await db.execute(update(Project).where(Project.id == key).values(stage="reviewing"))
        first = (await owner.get(PROJECTS, params={"page_size": 1})).json()["data"]
        assert first["items"][0]["id"] != item["id"]
        assert first["attention"][0]["id"] == item["id"]
        assert sum(group["count"] for group in first["groups"]) == 2
        hidden = (await other.get(PROJECTS)).json()["data"]
        assert not hidden["attention"] and not hidden["groups"]
        async with sessions.begin() as db:
            db.add(ProjectMember(project_id=key, user_id=viewer, role="viewer"))
        shared = (await other.get(PROJECTS + "?stage=reviewing")).json()["data"]
        assert shared["total"] == 1 and not shared["attention"]
        closed = (await owner.get(PROJECTS + "?stage=reviewing&is_completed=true")).json()["data"]
        assert closed["total"] == 0 and not closed["attention"]
        second = (await owner.get(PROJECTS, params={"q": "二期"})).json()["data"]
        assert not second["attention"] and sum(group["count"] for group in second["groups"]) == 1
        assert (await owner.get(PROJECTS + "?stage=missing")).status_code == 422


@requires_db
def test_project_concurrency_and_completion(monkeypatch):
    """验证完成条件与并发修改的版本冲突处理。"""
    asyncio.run(check_completion(monkeypatch))


async def check_completion(monkeypatch):
    """检查状态切换、并发更新和历史事件的一致性。"""
    async with project_api(monkeypatch) as (client, _, sessions, _refresh):
        project = (await client.post(PROJECTS, json={"name": "示例项目"})).json()["data"]
        path = f"{PROJECTS}/{project['id']}"
        project_id = UUID(project["id"])
        async with sessions.begin() as db:
            revision = Revision(project_id=project_id, template_version="1", rules_version="1", scope={})
            db.add(revision)
            await db.flush()
            question = Question(project_id=project_id, revision_id=revision.id, prompt="请确认单位")
            job = Job(
                project_id=project_id,
                revision_id=revision.id,
                kind="design",
                status="running",
                idempotency_key="job",
            )
            db.add_all([question, job])

        detail = (await client.get(path)).json()["data"]
        assert detail["open_questions"][0]["prompt"] == "请确认单位"
        assert (await client.get(PROJECTS)).json()["data"]["items"][0]["open_question_count"] == 1
        mark = {"expected_version": 1, "is_completed": True}
        pending = await client.patch(path, json={**mark, "name": "禁止部分修改"})
        assert pending.status_code == 409 and pending.json()["data"]["code"] == "PROJECT_HAS_OPEN_QUESTIONS"
        assert (await client.get(path)).json()["data"]["name"] == project["name"]
        async with sessions.begin() as db:
            await db.execute(update(Question).where(Question.id == question.id).values(resolved_at=datetime.now(UTC)))
        assert (await client.patch(path, json=mark)).json()["data"]["code"] == "PROJECT_HAS_ACTIVE_JOBS"
        async with sessions.begin() as db:
            await db.execute(update(Job).where(Job.id == job.id).values(kind="pdf"))
        # 两个独立连接提交同一版本，只允许一次修改。
        responses = await asyncio.gather(client.patch(path, json=mark), client.patch(path, json=mark))
        assert sorted(response.status_code for response in responses) == [200, 409]
        conflict = next(r for r in responses if r.status_code == 409)
        assert conflict.json()["data"]["code"] == "PROJECT_VERSION_CONFLICT"
        assert conflict.json()["message"] == "项目已被修改，请刷新后重试"
        assert (await client.get(PROJECTS + "?is_completed=true")).json()["data"]["total"] == 1
        assert (await client.get(PROJECTS + "?is_completed=false")).json()["data"]["total"] == 0
        unchanged = await client.patch(path, json={"expected_version": 2, "is_completed": True})
        assert unchanged.json()["data"]["version"] == 2
        reopened = (await client.patch(path, json={"expected_version": 2, "is_completed": False})).json()["data"]
        assert reopened["version"] == 3 and not reopened["is_completed"]
        assert reopened["stage"] == project["stage"]
        events = (await client.get(path + "/events")).json()["data"]
        assert events["total"] == 2
        assert [(x["was_completed"], x["is_completed"], x["created_by"]) for x in events["items"]] == [
            (True, False, "owner"),
            (False, True, "owner"),
        ]
