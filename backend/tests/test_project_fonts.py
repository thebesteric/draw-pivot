"""通过隔离项目验证项目共享字体、目录优先级、刷新版本和权限收回。"""

import asyncio
from uuid import UUID

from sqlalchemy import delete, select, update

from backend.core.config import Settings, get_settings
from backend.main import app
from backend.repositories.font_repository import FontRepository
from backend.storage.fonts import FontStore
from backend.storage.schema import ProjectMember, User
from backend.tests.test_cad_labels import stroke_fonts
from backend.tests.test_projects import PROJECTS, project_api, requires_db


@requires_db
def test_project_fonts(tmp_path, monkeypatch):
    """使用临时存储和两个测试用户，验证只有项目编辑者可以修改项目字体。"""
    asyncio.run(check_project_fonts(tmp_path, monkeypatch))


async def check_project_fonts(tmp_path, monkeypatch):
    """同名个人与项目字体按目录隔离，撤销成员关系后不能读取字体或目录版本。"""
    settings = Settings(cad_font_upload_dir=tmp_path / "uploads", cad_font_dir=tmp_path / "system", file_storage_root=tmp_path / "files")
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    stroke_fonts(tmp_path / "samples")
    content = (tmp_path / "samples" / "mini.shx").read_bytes()
    files = {"file": ("Mini.SHX", content)}
    confirmed = {"license_confirmed": "true"}
    async with project_api(monkeypatch) as (owner, other, sessions, _):
        project = (await owner.post(PROJECTS, json={"name": "共享字体"})).json()["data"]
        pid = UUID(project["id"])
        base = f"{PROJECTS}/{pid}"
        url = base + "/cad-fonts"
        private = "/api/v1/me/cad-fonts"
        revision = url + "/revision"
        first = (await owner.get(revision)).json()["data"]
        assert (await other.get(url)).status_code == (await other.get(revision)).status_code == 404
        assert (await other.post(url, files=files, data=confirmed)).status_code == 404
        assert (await owner.post(url, files=files)).status_code == 422
        assert (await owner.post(private, files=files, data=confirmed)).status_code == 201
        personal = (await owner.get(revision)).json()["data"]
        assert personal != first
        assert (await owner.get(url)).json()["data"]["items"] == []
        monkeypatch.setattr(settings, "cad_project_font_mb", 0)
        assert (await owner.post(url, files=files, data=confirmed)).json()["data"]["code"] == "PROJECT_FONT_QUOTA"
        monkeypatch.setattr(settings, "cad_project_font_mb", 1)
        result = await owner.post(url, files=files, data=confirmed)
        assert result.status_code == 201, result.text[:250]
        item = result.json()["data"]
        assert item["scope_type"] == "PROJECT" and "storage_key" not in item
        target = url + "/" + item["id"]
        assert (await owner.delete(private + "/" + item["id"])).status_code == 404
        assert (await owner.post(url, files=files, data=confirmed)).status_code == 409
        shared = (await owner.get(revision)).json()["data"]
        assert shared != personal and (await owner.get(revision + "?system_fonts_only=true")).json()["data"] == first
        async with sessions() as db:
            uid = await db.scalar(select(User.id).where(User.username == "other"))
            rows = await FontRepository(db).entries(UUID(project["owner_id"]), project_id=pid, include_system=True)
            assert FontStore(settings).sources(rows)["mini.shx"][2] == "PROJECT"
            member = ProjectMember(project_id=pid, user_id=uid, role="viewer")
            db.add(member)
            await db.commit()
        library = (await other.get(url)).json()["data"]
        assert library["items"] == [item] and library["used_bytes"] == len(content)
        assert (await other.get(revision)).json()["data"] == shared
        assert (await other.post(url, files=files, data=confirmed)).status_code == 403
        assert (await other.delete(target)).status_code == 403
        async with sessions() as db:
            await db.execute(update(ProjectMember).where(ProjectMember.id == member.id).values(role="editor"))
            await db.commit()
        assert (await other.put(target, json={"is_enabled": False})).status_code == 200
        assert (await owner.get(revision)).json()["data"] == personal
        assert (await other.put(target, json={"is_enabled": True})).status_code == 200
        assert (await other.delete(target)).status_code == 200
        assert (await owner.get(revision)).json()["data"] == personal
        assert len(list(settings.cad_font_upload_dir.iterdir())) == 1
        async with sessions() as db:
            await db.execute(delete(ProjectMember).where(ProjectMember.id == member.id))
            await db.commit()
        assert (await other.get(revision)).status_code == (await other.get(url)).status_code == 404
        assert (await owner.patch(base, json={"is_completed": True, "expected_version": 1})).status_code == 200
        assert (await owner.post(url, files=files, data=confirmed)).status_code == 409
        assert (await owner.get(url)).status_code == 200
