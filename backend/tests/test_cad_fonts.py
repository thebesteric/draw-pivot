"""验证字体依赖、共享目录、管理员写权限和隔离存储。"""

import asyncio
import hashlib
from io import BytesIO
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.schema import CreateSchema
from uuid_utils.compat import uuid7

from backend.adapters.cad.fonts import FontRegistry
from backend.api.v1.auth import current_user
from backend.core.config import Settings, get_settings
from backend.domain.cad import FontStyle
from backend.main import app
from backend.repositories.font_repository import FontRepository
from backend.schemas.auth import Profile
from backend.services.errors import InvalidMaterial
from backend.services.font_service import initialize_fonts
from backend.storage.database import create_engine, get_db
from backend.storage.fonts import FontStore, font_name
from backend.storage.schema import CadFont, CadFontScope, Project, User
from backend.tests.test_cad_labels import stroke_fonts
from backend.tests.test_projects import requires_db


def test_dependency_status(tmp_path):
    """应分别报告停用、缺失、摘要异常和缺字，不将组合字体误报为一个文件。"""
    folder = tmp_path / "fonts"
    stroke_fonts(folder)
    source = folder / "mini.shx"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    style = FontStyle(
        source="MINI / wide.shx",
        family="fang",
        substitute=True,
        anchor="start",
        baseline="alphabetic",
        width=1,
        bold=False,
        italic=False,
    )
    for entry, status in (
        (None, "disabled"),
        ((str(source), "0" * 64), "invalid"),
        ((str(source), digest), "available"),
    ):
        library = FontRegistry({"mini.shx": entry})
        library.layout("1", "A", style)
        states = {item.name: item.status for item in library.dependencies()}
        assert states == {"MINI": status, "wide.shx": "missing"}
        assert bool(library.runs) == (status == "available")
    # 图纸省略扩展名时仍然要显示与实际字形一致的个人来源。
    library = FontRegistry({"mini.shx": (str(source), digest, "USER")})
    library.layout("1", "A", style)
    assert {item.name: item.scope_type for item in library.dependencies()} == {"MINI": "USER", "wide.shx": None}
    library = FontRegistry(folder)
    library.layout("2", "B", style)
    assert {item.name: item.status for item in library.dependencies()} == {"MINI": "partial", "wide.shx": "available"}


def test_name_and_manifest(tmp_path):
    """目录遍历、控制字符和未支持类型不进入存储。"""
    for name in ("../a.shx", "a\\b.ttf", "a.shx.exe", "bad\x00.ttf", "C:demo.ttc"):
        with pytest.raises(InvalidMaterial):
            font_name(name)
    assert font_name("HZTXT.SHX") == "hztxt.shx"


def test_font_directories(tmp_path):
    """验证字体目录独立于项目原件，上传文件不参与启动时的系统字体登记。"""
    settings = Settings(
        cad_font_dir=tmp_path / "fonts" / "system",
        cad_font_upload_dir=tmp_path / "fonts" / "uploads",
        file_storage_root=tmp_path / "projects",
    )
    store = FontStore(settings)
    store.local.parent.mkdir()
    stroke_fonts(store.local)
    content = (store.local / "mini.shx").read_bytes()
    uploaded = store.save(uuid4(), "personal.shx", BytesIO(content))
    assert store.path(uploaded) == settings.cad_font_upload_dir / uploaded.storage_key
    assert store.path(uploaded).read_bytes() == content
    assert not settings.file_storage_root.exists()
    assert {item["storage_key"] for item in store.discover(set())} == {"mini.shx", "wide.shx"}
    with pytest.raises(ValidationError, match="separate directories"):
        Settings(cad_font_dir=store.local, cad_font_upload_dir=store.uploads / ".." / "system")


@requires_db
def test_font_library(tmp_path, monkeypatch):
    """在临时模式与外层回滚事务中验证真实接口及数据库唯一约束。"""
    asyncio.run(check_font_library(tmp_path, monkeypatch))


async def check_font_library(tmp_path, monkeypatch):
    """所有请求使用临时表和嵌套事务，不更改系统账号或运行中的字体库。"""
    settings = Settings(
        cad_font_dir=tmp_path / "system",
        cad_font_upload_dir=tmp_path / "uploads",
        file_storage_root=tmp_path / "projects",
    )
    stroke_fonts(settings.cad_font_dir)
    content = (settings.cad_font_dir / "mini.shx").read_bytes()
    (settings.cad_font_dir / "mini.shx").unlink()
    engine = create_engine(settings)
    schema = "font_test_" + uuid4().hex
    try:
        async with engine.connect() as conn:
            await conn.execute(CreateSchema(schema))
            await conn.execution_options(schema_translate_map={None: schema})
            await conn.run_sync(User.__table__.create)
            await conn.run_sync(Project.__table__.create)
            await conn.run_sync(CadFont.__table__.create)
            await conn.run_sync(CadFontScope.__table__.create)
            sessions = async_sessionmaker(conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
            async with sessions() as db:
                await initialize_fonts(db, settings)
                await initialize_fonts(db, settings)
                actor = User(username="test", password_hash="unused", is_active=True, is_admin=True)
                db.add(actor)
                await db.commit()
                profile = Profile.model_validate(actor)

            async def session():
                """每个请求均有独立保存点，隔离失败的上传。"""
                async with sessions() as db:
                    db.info["audit_actor"] = profile.username
                    yield db

            monkeypatch.setitem(app.dependency_overrides, get_db, session)
            monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
            monkeypatch.setitem(app.dependency_overrides, current_user, lambda: profile)
            url = "/api/v1/cad-fonts"
            async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client:
                profile.is_admin = False
                assert (await client.get(url)).status_code == 403
                files = {"file": ("Mini.SHX", content)}
                assert (await client.post(url, files=files)).status_code == 403
                profile.is_admin = True
                directory = (await client.get(url)).json()["data"]
                assert len(directory) == 1 and directory[0]["font_type"] == "BIGFONT"
                assert "storage_key" not in directory[0]
                assert (await client.post(url, files=files)).status_code == 422
                confirmed = {"license_confirmed": "true"}
                bad = await client.post(url, files={"file": ("fake.shx", content[:30])}, data=confirmed)
                assert bad.status_code == 422 and bad.json()["data"]["code"] == "FONT_INVALID"
                response = await client.post(url, files=files, data=confirmed)
                assert response.status_code == 201
                item = response.json()["data"]
                assert item["file_name"] == "mini.shx" and item["is_enabled"]
                assert (await client.post(url, files=files, data=confirmed)).status_code == 409
                assert len(list(settings.cad_font_upload_dir.iterdir())) == 1
                path = url + "/" + item["id"]
                assert not (await client.put(path, json={"is_enabled": False})).json()["data"]["is_enabled"]
                assert (await client.put(path, json={"is_enabled": True})).json()["data"]["is_enabled"]
                local = url + "/" + directory[0]["id"]
                assert (await client.put(local, json={"is_enabled": False})).status_code == 200
                assert (await client.put(local, json={"is_enabled": True})).status_code == 422
                async with sessions() as db:
                    await initialize_fonts(db, settings)
                assert not (await client.get(url)).json()["data"][-1]["is_enabled"]
                # 两个普通账号共享物理文件，但不能读写彼此的归属记录。
                async with sessions() as db:
                    users = [User(username=name, password_hash="unused", is_active=True, is_admin=False) for name in ("one", "two")]
                    db.add_all(users)
                    await db.commit()
                    first, second = map(Profile.model_validate, users)
                admin = profile
                mine = "/api/v1/me/cad-fonts"
                profile = first
                system = mine + "/" + item["id"]
                off = {"is_enabled": False}
                assert (await client.delete(system)).status_code == 404
                assert (await client.put(system, json=off)).status_code == 404
                version = content.replace(b"Mini", b"Test")
                custom = {"file": ("MINI.shx", version)}
                response = await client.post(mine, files=custom, data=confirmed)
                assert response.status_code == 201, response.text
                personal = mine + "/" + response.json()["data"]["id"]

                async def source(owner):
                    """按预览使用的相同流程合并目录。"""
                    async with sessions() as db:
                        entries = await FontRepository(db).entries(owner, include_system=True)
                        return FontStore(settings).sources(entries)["mini.shx"]

                assert (await source(first.id))[2] == "USER"
                assert (await source(second.id))[2] == (await source(None))[2] == "SYSTEM"
                assert (await client.put(personal, json=off)).status_code == 200
                assert (await source(first.id))[2] == "SYSTEM"
                assert (await client.get(mine)).json()["data"]["used_bytes"] == len(version)
                assert (await client.put(personal, json={"is_enabled": True})).status_code == 200
                profile = second
                assert (await client.delete(personal)).status_code == 404
                assert (await client.put(personal, json=off)).status_code == 404
                directory = (await client.get(mine)).json()["data"]
                assert directory["used_bytes"] == 0 and all(i["scope_type"] == "SYSTEM" for i in directory["items"])
                monkeypatch.setattr(settings, "cad_personal_font_mb", 0)
                quota = await client.post(mine, files=custom, data=confirmed)
                assert quota.status_code == 413 and quota.json()["data"]["code"] == "FONT_QUOTA"
                monkeypatch.setattr(settings, "cad_personal_font_mb", 1)
                shared = await client.post(mine, files={"file": ("alias.shx", version)}, data=confirmed)
                assert shared.status_code == 201 and shared.json()["data"]["file_name"] == "alias.shx"
                uploads = settings.cad_font_upload_dir
                assert len(list(uploads.iterdir())) == 2
                assert (await client.delete(mine + "/" + shared.json()["data"]["id"])).is_success
                assert len(list(uploads.iterdir())) == 2
                profile = first
                assert (await client.delete(personal)).is_success
                assert len(list(uploads.iterdir())) == 1
                assert (await source(first.id))[2] == "SYSTEM"
                # 同一份系统文件可独立登记到个人库，但不能绕过管理员的全局停用。
                same = await client.post(mine, files=files, data=confirmed)
                assert same.status_code == 201 and len(list(uploads.iterdir())) == 1
                duplicate = mine + "/" + same.json()["data"]["id"]
                profile = admin
                assert (await client.put(path, json=off)).is_success
                profile = first
                assert await source(first.id) is None
                refused = await client.put(duplicate, json={"is_enabled": True})
                assert refused.status_code == 403 and refused.json()["data"]["code"] == "FONT_BLOCKED"
                assert (await client.delete(duplicate)).is_success
                assert len(list(uploads.iterdir())) == 1

                # 验证多选批量确认授权（含“同时启用”开关）、批量启停、单项容错及批量移除。
                profile = admin
                local_id = local.rsplit("/", 1)[-1]
                assert (
                    await client.post(
                        url + "/batch", json={"font_ids": [local_id], "action": "confirm_license", "license_confirmed": False, "also_enable": False}
                    )
                ).status_code == 422
                assert (await client.post(url + "/batch", json={"font_ids": [local_id], "action": "delete"})).status_code == 403
                missing_id = str(uuid7())
                confirm_only = (
                    await client.post(
                        url + "/batch",
                        json={
                            "font_ids": [local_id, missing_id],
                            "action": "confirm_license",
                            "license_confirmed": True,
                            "also_enable": False,
                        },
                    )
                ).json()["data"]
                assert len(confirm_only["succeeded"]) == 1
                assert confirm_only["succeeded"][0]["license_confirmed"] is True
                assert confirm_only["succeeded"][0]["is_enabled"] is False
                assert len(confirm_only["failed"]) == 1 and confirm_only["failed"][0]["code"] == "FONT_NOT_FOUND"

                confirm_enable = (
                    await client.post(
                        url + "/batch",
                        json={
                            "font_ids": [local_id, item["id"]],
                            "action": "confirm_license",
                            "license_confirmed": True,
                            "also_enable": True,
                        },
                    )
                ).json()["data"]
                assert len(confirm_enable["succeeded"]) == 2
                assert all(x["license_confirmed"] and x["is_enabled"] for x in confirm_enable["succeeded"])

                profile = first
                extra = (await client.post(mine, files=custom, data=confirmed)).json()["data"]
                removed_batch = (
                    await client.post(
                        mine + "/batch",
                        json={
                            "font_ids": [extra["id"], missing_id],
                            "action": "delete",
                        },
                    )
                ).json()["data"]
                assert removed_batch["deleted_ids"] == [extra["id"]]
                assert len(removed_batch["failed"]) == 1

                profile = admin
                await check_missing_uploads(sessions, settings, client, url, item, content)
            await conn.rollback()
    finally:
        await engine.dispose()


async def check_missing_uploads(sessions, settings, client, url, item, content):
    """覆盖首次登记、已绑定上传副本丢失、同名异内容、重复启动和批量授权。"""
    store = FontStore(settings)
    original = store.local / "MINI.SHX"
    original.write_bytes(content)
    alternate = content.replace(b"Mini", b"Next")
    extra = store.save(uuid7(), "alias.shx", BytesIO(alternate))
    async with sessions() as db:
        # 模拟以前上传过、尚未登记到系统库的文件。
        db.add(extra)
        await db.commit()
        await initialize_fonts(db, settings)
        scope, existing = next(pair for pair in await FontRepository(db).entries() if pair[0].font_name == "mini.shx")
        assert existing.source == "upload" and str(scope.id) == item["id"]
        assert store.path(existing).read_bytes() == content

    assert (await client.put(url + "/" + item["id"], json={"is_enabled": False})).is_success
    store.path(existing).unlink()
    store.path(extra).unlink()
    original.write_bytes(content.replace(b"Mini", b"Diff"))
    (store.local / "NEW.SHX").write_bytes(alternate)
    async with sessions() as db:
        await initialize_fonts(db, settings)
        rows = {scope.font_name: (scope, font) for scope, font in await FontRepository(db).entries()}
        assert rows["mini.shx"][1].source == "upload"
        new_scope, recovered = rows["new.shx"]
        assert recovered.id == extra.id and store.path(recovered) == store.local / "NEW.SHX"
        assert not new_scope.license_confirmed

    original.write_bytes(content)
    async with sessions() as db:
        await initialize_fonts(db, settings)
        await initialize_fonts(db, settings)
        rows = {scope.font_name: (scope, font) for scope, font in await FontRepository(db).entries()}
        scope, recovered = rows["mini.shx"]
        assert str(scope.id) == item["id"] and recovered.id == existing.id and store.path(recovered) == original
        assert scope.license_confirmed and not scope.is_enabled and not recovered.is_enabled
        assert rows["new.shx"][0].id == new_scope.id

    request = {"font_ids": [item["id"], str(new_scope.id)], "action": "confirm_license", "license_confirmed": True, "also_enable": True}
    result = (await client.post(url + "/batch", json=request)).json()["data"]
    assert not result["failed"] and len(result["succeeded"]) == 2
    assert all(row["license_confirmed"] and row["is_enabled"] for row in result["succeeded"])
