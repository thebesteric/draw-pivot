"""项目原件和对话使用隔离目录、独立数据库模式及真实认证请求。"""

import asyncio
import hashlib
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.schemas.workspace import MessageCreate
from backend.services.errors import InvalidMaterial, UploadTooLarge
from backend.storage.files import LocalFileStore
from backend.storage.schema import Project, ProjectMember
from backend.tests.test_projects import PROJECTS, project_api, requires_db


def test_local_storage(tmp_path):
    """拒绝伪装文件、目录穿越和超长内容，写入失败不应留下半个原件。"""
    store = LocalFileStore(tmp_path, 8)
    path = store.path(uuid4(), uuid4())
    for filename in ("../a.txt", "a.exe", "fake.pdf"):
        with pytest.raises(InvalidMaterial):
            store.save(path, BytesIO(b"test"), filename, "supplement")
    with pytest.raises(UploadTooLarge):
        store.save(path, BytesIO(b"123456789"), "a.txt", "document")
    assert not path.exists()
    with pytest.raises(ValidationError):
        MessageCreate(client_request_id="empty", content="   ")


@requires_db
def test_file_category_filter(monkeypatch, tmp_path):
    """同一格式可用于不同用途，筛选依据上传类别而非扩展名。"""
    monkeypatch.setenv("FILE_STORAGE_ROOT", str(tmp_path))
    asyncio.run(check_file_category_filter(monkeypatch))


async def check_file_category_filter(monkeypatch):
    """验证跨页筛选、全部类别的计数与项目可见性。"""
    async with project_api(monkeypatch) as (owner, other, _, _):
        project = (await owner.post(PROJECTS, json={"name": "分类测试"})).json()["data"]
        path = f"{PROJECTS}/{project['id']}"
        files = path + "/files"
        for category in ("document", "document", "supplement"):
            result = await owner.post(files, files={"file": ("说明.md", b"# Notes")}, data={"category": category})
            assert result.status_code == 201
        first = (await owner.get(files + "?page_size=1")).json()["data"]
        assert first["total"] == 3 and first["items"][0]["category"] == "supplement"
        second = (await owner.get(files + "?category=document&page_size=1&page=2")).json()["data"]
        assert second["total"] == 2 and second["items"][0]["category"] == "document"
        assert (await owner.get(files + "?category=render")).json()["data"]["total"] == 0
        assert (await owner.get(path)).json()["data"]["material_counts"] == {"document": 2, "supplement": 1}
        assert (await other.get(files + "?category=document")).status_code == 404
        assert (await owner.get(files + "?category=unknown")).status_code == 422


@requires_db
def test_workspace(monkeypatch, tmp_path):
    """验证同名文件保留、消息去重、附件定位、历史分页和权限隔离。"""
    monkeypatch.setenv("FILE_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    asyncio.run(check_workspace(monkeypatch, tmp_path))


async def check_workspace(monkeypatch, tmp_path):
    """交替使用不同项目与不同身份，验证上传的实际字节和留言关系。"""
    async with project_api(monkeypatch) as (owner, other, sessions, _):
        first = (await owner.post(PROJECTS, json={"name": "住宅"})).json()["data"]
        second = (await owner.post(PROJECTS, json={"name": "办公室"})).json()["data"]
        path = f"{PROJECTS}/{first['id']}"
        elsewhere = f"{PROJECTS}/{second['id']}"
        files, messages = path + "/files", path + "/messages"

        async def upload(client, content: bytes):
            """重复使用相同文件名，确保存储按编号隔离。"""
            return await client.post(files, files={"file": ("图纸说明.txt", content)}, data={"category": "document"})

        assert (await upload(other, b"other")).status_code == 404
        assert (await upload(owner, b"")).status_code == 422
        assert (await upload(owner, b"x" * (1024**2 + 1))).status_code == 413
        assert not list(tmp_path.rglob("*"))
        # 模拟原件写入后数据库提交失败，数据库和目录都不应留下文件。
        with monkeypatch.context() as patch:
            patch.setattr(AsyncSession, "commit", AsyncMock(side_effect=SQLAlchemyError("Commit failed.")))
            assert (await upload(owner, b"rollback")).status_code == 503
        assert not any(path.is_file() for path in tmp_path.rglob("*"))
        assert (await owner.get(files)).json()["data"]["total"] == 0
        ids = []
        for content in (b"first", b"second"):
            response = await upload(owner, content)
            assert response.status_code == 201
            item = response.json()["data"]
            assert item["original_name"] == "图纸说明.txt"
            assert "storage_key" not in item and item["created_by"] == "owner"
            assert item["sha256"] == hashlib.sha256(content).hexdigest()
            ids.append(item["id"])
        assert ids[0] != ids[1]
        assert (await owner.get(path)).json()["data"]["material_counts"] == {"document": 2}
        assert not (await owner.get(elsewhere)).json()["data"]["material_counts"]
        assert (await owner.get(files)).json()["data"]["total"] == 2
        assert (await owner.get(elsewhere + "/files")).json()["data"]["total"] == 0
        assert (await owner.get(f"{files}/{ids[0]}")).content == b"first"
        assert (await owner.get(f"{files}/{ids[1]}")).content == b"second"
        assert (await owner.get(f"{elsewhere}/files/{ids[0]}")).status_code == 404
        assert (await other.get(f"{files}/{ids[0]}")).status_code == 404
        payload = {"content": "请按最新版本处理", "client_request_id": "request_1", "file_ids": ids}
        assert (await owner.post(elsewhere + "/messages", json=payload)).status_code == 422
        assert (await other.get(messages)).status_code == 404
        results = await asyncio.gather(*(owner.post(messages, json=payload) for _ in range(2)))
        assert all(response.status_code == 200 for response in results)
        original = results[0].json()["data"]
        assert results[1].json()["data"] == original
        assert [f["id"] for f in original["files"]] == ids
        assert (await owner.post(messages, json=payload | {"content": "冲突"})).status_code == 409
        follow = (await owner.post(messages, json={"content": "补充说明", "client_request_id": "request_2"})).json()[
            "data"
        ]
        newest = (await owner.get(messages, params={"limit": 1})).json()["data"]
        assert newest == {"items": [follow], "has_more": True}
        assert (await owner.get(messages, params={"before": follow["id"]})).json()["data"]["items"] == [original]
        assert (await owner.get(messages, params={"file_id": ids[0]})).json()["data"]["items"] == [original]
        assert (await owner.get(elsewhere + "/messages")).json()["data"]["items"] == []
        other_id = UUID((await other.get("/api/v1/auth/me")).json()["data"]["id"])
        async with sessions.begin() as db:
            db.add(ProjectMember(project_id=UUID(first["id"]), user_id=other_id, role="viewer"))
            await db.execute(update(Project).where(Project.id == UUID(first["id"])).values(is_completed=True))
        assert (await other.get(f"{files}/{ids[0]}")).content == b"first"
        assert (await other.get(messages)).json()["data"]["items"] == [original, follow]
        for client, status in ((owner, 409), (other, 403)):
            assert (await upload(client, b"forbidden")).status_code == status
            assert (
                await client.post(messages, json=payload | {"client_request_id": "request_3"})
            ).status_code == status
        assert (await owner.get(files)).json()["data"]["total"] == 2
