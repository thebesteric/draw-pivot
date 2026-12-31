"""以隔离的 PostgreSQL 表和独立请求事务验证系统权限。"""

import asyncio
import secrets
import sys
from getpass import GetPassWarning
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from uuid_utils.compat import uuid7

from backend import create_user
from backend.core.security import passwords
from backend.domain.resources import BUSINESS_RESOURCES
from backend.schemas.auth import SelfProfileUpdate
from backend.schemas.rbac import ProfileReviewDecision, ResourceCreate, UserCreate
from backend.services.auth_service import AuthService
from backend.services.errors import Conflict, InvalidMaterial
from backend.services.rbac_service import initialize_resources
from backend.storage.avatars import validate_avatar
from backend.storage.schema import Resource, Role, User
from backend.tests.test_projects import project_api, requires_db

API = "/api/v1"
LOGIN = f"{API}/auth/login"
ME = f"{API}/auth/me"
USERS = f"{API}/users"
ROLES = f"{API}/roles"
RESOURCES = f"{API}/resources"


def test_business_resource_catalog():
    """登记前检查清单，避免新增功能与已有名称或同类型资源标识重复。"""
    keys = {(item.resource_type, item.resource_value) for item in BUSINESS_RESOURCES}
    names = {item.resource_name for item in BUSINESS_RESOURCES}
    assert len(keys) == len(names) == len(BUSINESS_RESOURCES)
    assert {("menu", "/projects"), ("menu", "/projects/:projectId")} <= keys
    for key in (
        "project:create",
        "project:rename",
        "project:complete",
        "project:reopen",
        "project:events",
        "file:list",
        "file:upload",
        "file:preview",
        "file:download",
        "file:messages",
        "message:history",
        "message:send",
        "message:attach",
    ):
        assert ("button", key) in keys


def test_account_inputs():
    """核对账号边界、密码遮蔽、大陆手机号校验、头像魔数校验及资源类型限制。"""
    data = {"username": "  designer  ", "password": "test-only-password", "display_name": "  林清浅  ", "phone": " 13800138000 "}
    user = UserCreate(**data)
    assert user.username == "designer" and data["password"] not in repr(user)
    assert user.display_name == "林清浅" and user.phone == "13800138000"
    empty_optional = UserCreate(username="guest", password="test-only-password", display_name="  ", phone="  ")
    assert empty_optional.display_name is None and empty_optional.phone is None
    for extra in (
        {"username": " "},
        {"password": "short"},
        {"phone": "12345678901"},
        {"phone": "1380013800"},
        {"phone": "138001380000"},
        {"phone": "23800138000"},
        {"role_ids": []},
        {"is_active": True},
        {"is_admin": True},
    ):
        with pytest.raises(ValidationError):
            UserCreate(**(data | extra))
    with pytest.raises(ValidationError):
        SelfProfileUpdate(display_name="张三", phone="invalid-phone")
    assert ProfileReviewDecision(approved=False, review_note="  ").review_note is None
    assert validate_avatar("pic.PNG", b"\x89PNG\r\n\x1a\nxxxx") == ".png"
    assert validate_avatar("pic.jpeg", b"\xff\xd8\xff\xe0xxxx") == ".jpg"
    assert validate_avatar("pic.webp", b"RIFF1234WEBPxxxx") == ".webp"
    for bad_name, bad_head in (
        ("x.svg", b"<svg></svg>"),
        ("x.png", b"not-a-png"),
        ("x.png", b""),
    ):
        with pytest.raises(InvalidMaterial):
            validate_avatar(bad_name, bad_head)
    with pytest.raises(ValidationError):
        ResourceCreate(resource_name="未定义", resource_value="x", resource_type="unknown")


@requires_db
def test_rbac(monkeypatch):
    """验证并发初始化、授权的增删和受保护操作。"""
    asyncio.run(check_rbac(monkeypatch))


async def check_rbac(monkeypatch):
    """使用两个真实客户端，保持普通用户的旧令牌以验证授权变化。"""
    async with project_api(monkeypatch) as (admin, other, sessions, _):

        async def bootstrap():
            """每次启动使用独立事务。"""
            async with sessions() as db:
                await initialize_resources(db)

        await asyncio.gather(bootstrap(), bootstrap())
        async with sessions() as db:
            assert await db.scalar(select(User).where(User.username == "root")) is None
            assert await db.scalar(select(Role)) is None
            catalog = list(await db.scalars(select(Resource)))
            assert len(catalog) == len(BUSINESS_RESOURCES)
            assert all(item.created_by == "system" for item in catalog)
            assert {(r.resource_type, r.resource_value) for r in catalog} == {
                (r.resource_type, r.resource_value) for r in BUSINESS_RESOURCES
            }
            original = {r.resource_value: r.id for r in catalog}
        credentials = {"username": "root", "password": secrets.token_urlsafe()}

        async def provision():
            """模拟两个命令进程同时首次创建 root，各自使用独立事务。"""
            async with sessions() as db:
                return await AuthService(db).create_root(credentials["password"])

        outcomes = await asyncio.gather(provision(), provision(), return_exceptions=True)
        assert sum(isinstance(item, Conflict) and item.code == "USERNAME_TAKEN" for item in outcomes) == 1
        assert sum(not isinstance(item, Exception) and item.is_admin for item in outcomes) == 1
        login = (await admin.post(LOGIN, json=credentials)).json()["data"]
        admin.headers["Authorization"] = f"Bearer {login['access_token']}"
        root = login["user"]
        assert (await admin.get(ME)).json()["data"] == root
        assert root["is_admin"] and root["resources"] == []
        assert (await admin.get(ROLES)).json()["data"] == []
        empty = {"role_ids": [], "resource_ids": []}
        assert (await admin.put(f"{USERS}/{root['id']}/grants", json=empty)).status_code == 403
        assert (await admin.put(f"{USERS}/{root['id']}/admin", json={"is_admin": False})).status_code == 403

        resources = (await admin.get(RESOURCES)).json()["data"]
        assert all(not {"order_index", "parent_id"}.intersection(r) for r in resources)
        ids = {r["resource_value"]: r["id"] for r in resources}
        assert {key: str(value) for key, value in original.items()} == ids
        assert {"/projects", "/projects/:projectId", "file:download", "message:send"} <= ids.keys()

        account = {"username": "designer", "password": "temporary-test"}
        assert (await other.post(USERS, json=account)).status_code == 403
        results = await asyncio.gather(admin.post(USERS, json=account), admin.post(USERS, json=account))
        assert sorted(r.status_code for r in results) == [201, 409]
        result = next(r for r in results if r.status_code == 201)
        assert result.json()["code"] == result.json()["http_status"] == 201
        assert set(result.json()["data"]) == {
            "id",
            "username",
            "display_name",
            "phone",
            "avatar_key",
            "is_admin",
            "is_active",
        }
        assert result.json()["data"]["is_admin"] is False
        assert account["password"] not in result.text
        async with sessions() as db:
            user = await db.scalar(select(User).where(User.username == "designer"))
            assert user.created_by == "root" and user.password_hash != account["password"]
        assert (await admin.post(LOGIN, json=account)).json()["data"]["user"]["resources"] == []
        project = (await other.post(f"{API}/projects", json={"name": "private"})).json()["data"]
        assert (await admin.get(f"{API}/projects/{project['id']}")).status_code == 404

        custom = {"resource_name": "自定义菜单", "resource_type": "menu", "resource_value": "/reports"}
        assert (await admin.post(RESOURCES, json=custom | {"parent_id": str(uuid7())})).status_code == 422
        assert (await admin.post(RESOURCES, json=custom | {"order_index": 1})).status_code == 422
        menu = (await admin.post(RESOURCES, json=custom)).json()["data"]
        assert (await admin.post(RESOURCES, json=custom)).status_code == 409
        other_id = (await other.get(ME)).json()["data"]["id"]
        grants = f"{USERS}/{other_id}/grants"
        assert (await admin.put(grants, json=empty | {"resource_ids": [menu["id"]]})).status_code == 200
        assert (await other.post(USERS, json=account)).status_code == 403
        role = {
            "role_name": "项目设计师",
            "resource_ids": [ids["/projects"], ids["project:create"], ids["file:download"]],
        }
        created = (await admin.post(ROLES, json=role)).json()["data"]
        assert (await admin.post(ROLES, json=role)).status_code == 409
        assigned = {"role_ids": [created["id"]], "resource_ids": [ids["project:create"]]}
        assert (await admin.put(grants, json=assigned)).status_code == 200
        await bootstrap()
        assert (await admin.get(grants)).json()["data"] == assigned
        assert (await admin.get(ROLES)).json()["data"][0]["id"] == created["id"]
        assert menu in (await admin.get(RESOURCES)).json()["data"]
        assert len((await other.get(ME)).json()["data"]["resources"]) == 3
        assert (await other.get(USERS)).status_code == 403
        assert (await other.post(USERS, json=account | {"username": "new"})).status_code == 403
        assert (await other.put(grants, json=empty)).status_code == 403
        assert (await other.post(ROLES, json=role)).status_code == 403
        assert (await admin.put(grants, json=empty | {"resource_ids": [str(uuid7())]})).status_code == 404
        assert (await admin.get(grants)).json()["data"] == assigned

        # 撤销角色资源后仍保留直接授权，两种授权均不授予管理能力。
        role_url = f"{ROLES}/{created['id']}/resources"
        assert (await admin.put(role_url, json={"resource_ids": []})).status_code == 200
        assert (await other.get(USERS)).status_code == 403
        assert (await other.post(USERS, json=account | {"username": "direct"})).status_code == 403
        assert [r["id"] for r in (await other.get(ME)).json()["data"]["resources"]] == [ids["project:create"]]
        assert (await admin.put(grants, json=empty)).status_code == 200
        assert (await other.post(USERS, json=account)).status_code == 403

        # 竞争替换同一账号时，最终状态必须等于某次完整写入。
        left = empty | {"role_ids": [created["id"]]}
        right = empty | {"resource_ids": [ids["/projects"]]}
        results = await asyncio.gather(admin.put(grants, json=left), admin.put(grants, json=right))
        assert all(r.status_code == 200 for r in results)
        assert (await admin.get(grants)).json()["data"] in (left, right)

        # 同一角色也必须串行替换，避免两个请求各写入一半。
        choices = [{"resource_ids": [ids[key]]} for key in ("/projects", "project:create")]
        results = await asyncio.gather(*(admin.put(role_url, json=choice) for choice in choices))
        assert all(r.status_code == 200 for r in results)
        roles = (await admin.get(ROLES)).json()["data"]
        actual = next(r for r in roles if r["id"] == created["id"])
        assert {"resource_ids": actual["resource_ids"]} in choices

        second = (await admin.post(LOGIN, json=credentials)).json()["data"]
        change = {"current_password": credentials["password"], "new_password": secrets.token_urlsafe()}
        url = f"{API}/auth/password"
        assert (await admin.put(url, json=change | {"current_password": "wrong"})).status_code == 403
        assert (await admin.put(url, json=change)).status_code == 200
        await bootstrap()
        assert (await admin.get(ME)).status_code == 401
        refresh = {"Authorization": f"Bearer {second['refresh_token']}"}
        assert (await admin.post(f"{API}/auth/refresh", headers=refresh)).status_code == 401
        assert (await admin.post(LOGIN, json=credentials)).status_code == 401
        assert (await admin.post(LOGIN, json=credentials | {"password": change["new_password"]})).status_code == 200


def test_create_user_command(monkeypatch):
    """命令行隐藏两次输入，只在密码一致时调用创建入口，无法隐藏时禁止回退。"""
    monkeypatch.setattr(sys, "argv", ["backend.create_user", "root"])
    create = AsyncMock()
    monkeypatch.setattr(create_user, "create_user", create)
    secret = secrets.token_urlsafe()
    for inputs in ([secret, secrets.token_urlsafe()], [GetPassWarning()]):
        monkeypatch.setattr(create_user, "getpass", Mock(side_effect=inputs))
        with pytest.raises(SystemExit):
            create_user.main()
    create.assert_not_awaited()
    monkeypatch.setattr(create_user, "getpass", Mock(side_effect=[secret, secret]))
    create_user.main()
    create.assert_awaited_once_with("root", secret)


@requires_db
def test_existing_root_unchanged(monkeypatch):
    """启动与重复创建均不能提升或覆盖已有同名账号。"""
    asyncio.run(check_existing_root(monkeypatch))


async def check_existing_root(monkeypatch):
    """模拟已有普通同名账号，确认启动同步仅补缺失资源，保留密码和身份。"""
    async with project_api(monkeypatch) as (client, _, sessions, _):
        secret = secrets.token_urlsafe()
        async with sessions() as db:
            db.add(User(username="root", password_hash=passwords.hash(secret), is_admin=False))
            db.add(Resource(resource_type="button", resource_value="file:download", resource_name="已有下载入口"))
            await db.commit()
            await initialize_resources(db)
            resource = await db.scalar(select(Resource).where(Resource.resource_value == "file:download"))
            assert resource.resource_name == "已有下载入口"
            with pytest.raises(Conflict) as error:
                await AuthService(db).create_root(secrets.token_urlsafe())
            assert error.value.code == "USERNAME_TAKEN"
        response = await client.post(LOGIN, json={"username": "root", "password": secret})
        assert response.status_code == 200
        assert not response.json()["data"]["user"]["is_admin"]


@requires_db
def test_admin_boundaries(monkeypatch):
    """验证只有 root 能设置管理员，普通管理员只能管理其他普通用户。"""
    asyncio.run(check_admin_boundaries(monkeypatch))


async def check_admin_boundaries(monkeypatch):
    """覆盖提升、撤权、密码重置、旧会话失效及权限绕过尝试。"""
    async with project_api(monkeypatch) as (root, manager, sessions, _):
        secret = secrets.token_urlsafe()
        async with sessions() as db:
            await AuthService(db).create_root(secret)

        async def login(client, username, password):
            """对指定账号重新建立独立会话。"""
            response = await client.post(LOGIN, json={"username": username, "password": password})
            response.raise_for_status()
            data = response.json()["data"]
            client.headers["Authorization"] = f"Bearer {data['access_token']}"
            return data

        root_id = (await login(root, "root", secret))["user"]["id"]
        manager_id = (await manager.get(ME)).json()["data"]["id"]
        status = f"{USERS}/{manager_id}/admin"
        assert (await manager.put(status, json={"is_admin": True})).status_code == 403
        assert (await root.put(status, json={"is_admin": "true"})).status_code == 422
        assert (await root.put(status, json={"is_admin": True})).json()["data"]["is_admin"] is True
        assert (await manager.get(USERS)).status_code == 401
        assert (await login(manager, "other", "password-test"))["user"]["is_admin"] is True
        assert (await root.put(status, json={"is_admin": True})).status_code == 200
        assert (await manager.get(USERS)).status_code == 200
        assert (await manager.put(status, json={"is_admin": False})).status_code == 403
        account = {"username": "staff", "password": "temporary-test"}
        assert (await manager.post(USERS, json=account | {"is_admin": True})).status_code == 422
        for name in ("root", " Root ", "ROOT"):
            denied = await manager.post(USERS, json=account | {"username": name})
            assert denied.status_code == 409 and denied.json()["data"]["code"] == "USERNAME_RESERVED"
        created = (await manager.post(USERS, json=account)).json()["data"]
        assert not created["is_admin"]
        staff = f"{USERS}/{created['id']}"
        assert (await manager.put(staff + "/admin", json={"is_admin": True})).status_code == 403
        grants = {"role_ids": [], "resource_ids": []}
        assert (await manager.put(staff + "/grants", json=grants | {"is_admin": True})).status_code == 422
        item = {"resource_name": "报表", "resource_type": "menu", "resource_value": "/reports"}
        resource = (await manager.post(RESOURCES, json=item)).json()["data"]
        grants["resource_ids"] = [resource["id"]]
        assert (await manager.put(staff + "/grants", json=grants)).status_code == 200
        assert (await manager.get(staff + "/grants")).json()["data"] == grants
        reset = {"new_password": "new-staff-password"}
        for target in (root_id, manager_id):
            assert (await manager.put(f"{USERS}/{target}/password", json=reset)).status_code == 403
            assert (await manager.put(f"{USERS}/{target}/grants", json=grants)).status_code == 403

        # 管理员重置密码后，目标用户的旧访问令牌、刷新令牌和密码必须同时失效。
        old = (await root.post(LOGIN, json=account)).json()["data"]
        assert len(old["user"]["resources"]) == 1
        response = await manager.put(staff + "/password", json=reset)
        assert response.status_code == 200 and reset["new_password"] not in response.text
        assert (await root.get(ME, headers={"Authorization": f"Bearer {old['access_token']}"})).status_code == 401
        headers = {"Authorization": f"Bearer {old['refresh_token']}"}
        assert (await root.post(f"{API}/auth/refresh", headers=headers)).status_code == 401
        assert (await root.post(LOGIN, json=account)).status_code == 401
        assert (await root.post(LOGIN, json=account | {"password": reset["new_password"]})).status_code == 200

        assert (await root.put(staff + "/admin", json={"is_admin": True})).status_code == 200
        assert (await manager.put(staff + "/password", json=reset)).status_code == 403
        assert (await manager.put(staff + "/grants", json=grants)).status_code == 403
        assert (await root.put(staff + "/password", json={"new_password": "changed-by-root"})).status_code == 200
        assert (await root.put(status, json={"is_admin": False})).status_code == 200
        assert (await manager.get(USERS)).status_code == 401
        assert not (await login(manager, "other", "password-test"))["user"]["is_admin"]
        assert (await manager.get(USERS)).status_code == 403


@requires_db
def test_profile_avatar_and_approval(tmp_path, monkeypatch):
    """验证用户姓名、手机号、头像上传与普通用户修改资料的管理员审核流程。"""
    asyncio.run(check_profile_avatar_and_approval(tmp_path, monkeypatch))


async def check_profile_avatar_and_approval(tmp_path, monkeypatch):
    """覆盖创建附带资料、头像鉴权读取与替换、普通用户提交审核、驳回、重提与通过。"""
    from backend.core.config import Settings, get_settings
    from backend.main import app

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    async with project_api(monkeypatch) as (root, member, sessions, _):
        settings = Settings(avatar_storage_dir=tmp_path / "avatars")
        monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
        secret = secrets.token_urlsafe()
        async with sessions() as db:
            await AuthService(db, settings).create_root(secret)

        login = (await root.post(LOGIN, json={"username": "root", "password": secret})).json()["data"]
        root.headers["Authorization"] = f"Bearer {login['access_token']}"

        # 管理员创建带姓名与手机号的用户，并直接上传/读取/删除头像。
        created = (
            await root.post(
                USERS,
                json={
                    "username": "linqq",
                    "password": "temporary-password",
                    "display_name": "林清浅",
                    "phone": "13800138001",
                },
            )
        ).json()["data"]
        assert created["display_name"] == "林清浅" and created["phone"] == "13800138001"
        assert created["avatar_key"] is None

        bad_avatar = await root.put(
            f"{USERS}/{created['id']}/avatar",
            files={"file": ("evil.svg", b"<svg/>", "image/svg+xml")},
        )
        assert bad_avatar.status_code == 422 and bad_avatar.json()["data"]["code"] == "AVATAR_INVALID"

        uploaded = await root.put(
            f"{USERS}/{created['id']}/avatar",
            files={"file": ("face.png", png_bytes, "image/png")},
        )
        assert uploaded.status_code == 200
        avatar_key = uploaded.json()["data"]["avatar_key"]
        assert avatar_key and (tmp_path / "avatars" / avatar_key).is_file()

        fetched = await root.get(f"{USERS}/{created['id']}/avatar")
        assert fetched.status_code == 200 and fetched.content == png_bytes
        assert fetched.headers["x-content-type-options"] == "nosniff"

        cleared = await root.delete(f"{USERS}/{created['id']}/avatar")
        assert cleared.status_code == 200 and cleared.json()["data"]["avatar_key"] is None
        assert not (tmp_path / "avatars" / avatar_key).exists()
        assert (await root.get(f"{USERS}/{created['id']}/avatar")).status_code == 404

        # 普通用户自助换头像立即生效，改姓名和手机号进入管理员审核队列。
        self_avatar = await member.put(
            f"{API}/auth/me/avatar",
            files={"file": ("me.png", png_bytes, "image/png")},
        )
        assert self_avatar.status_code == 200 and self_avatar.json()["data"]["avatar_key"]

        bad_phone = await member.put(f"{API}/auth/me/profile", json={"display_name": "周砚", "phone": "12345"})
        assert bad_phone.status_code == 422

        req1 = await member.put(f"{API}/auth/me/profile", json={"display_name": "周砚", "phone": "13912345678"})
        assert req1.status_code == 200
        req1_data = req1.json()["data"]
        assert req1_data["applied"] is False
        assert req1_data["profile"]["display_name"] is None
        assert req1_data["request"]["status"] == "pending"
        assert req1_data["request"]["requested_display_name"] == "周砚"

        # 重复提交覆盖同一待审核申请，不产生多条 pending。
        req2 = await member.put(f"{API}/auth/me/profile", json={"display_name": "周砚之", "phone": "13912345679"})
        assert req2.status_code == 200 and req2.json()["data"]["request"]["id"] == req1_data["request"]["id"]
        requests = (await root.get(f"{API}/profile-requests")).json()["data"]
        assert len(requests) == 1 and requests[0]["requested_display_name"] == "周砚之"

        # 管理员驳回后，用户在 /auth/me 中可见驳回原因；再次提交并由管理员通过后正式生效。
        rejected = await root.put(
            f"{API}/profile-requests/{requests[0]['id']}/review",
            json={"approved": False, "review_note": "请核对手机号"},
        )
        assert rejected.status_code == 200 and rejected.json()["data"]["status"] == "rejected"
        assert (await member.get(ME)).json()["data"]["latest_profile_request"]["review_note"] == "请核对手机号"
        assert (await root.put(f"{API}/profile-requests/{requests[0]['id']}/review", json={"approved": True})).status_code == 409

        req3 = await member.put(f"{API}/auth/me/profile", json={"display_name": "周砚", "phone": "13912345678"})
        new_req_id = req3.json()["data"]["request"]["id"]
        approved = await root.put(f"{API}/profile-requests/{new_req_id}/review", json={"approved": True})
        assert approved.status_code == 200 and approved.json()["data"]["status"] == "approved"
        me_after = (await member.get(ME)).json()["data"]
        assert me_after["display_name"] == "周砚" and me_after["phone"] == "13912345678"

        # 管理员后台编辑用户资料也会记录变更前后快照，按用户维度可查完整历史。
        edited = await root.put(
            f"{USERS}/{me_after['id']}/profile",
            json={"display_name": "周砚·主案", "phone": "13912345678"},
        )
        assert edited.status_code == 200 and edited.json()["data"]["display_name"] == "周砚·主案"
        history = (await root.get(f"{USERS}/{me_after['id']}/profile-history")).json()["data"]
        assert len(history) == 3
        assert history[0]["change_source"] == "admin_edit"
        assert history[0]["previous_display_name"] == "周砚"
        assert history[0]["requested_display_name"] == "周砚·主案"
        assert history[1]["status"] == "approved" and history[1]["previous_display_name"] is None
        assert history[2]["status"] == "rejected" and history[2]["review_note"] == "请核对手机号"

        # 管理员本人修改资料直接生效，并同步记录到本人的变更历史。
        root_update = await root.put(f"{API}/auth/me/profile", json={"display_name": "总控管理员", "phone": "13600001111"})
        assert root_update.status_code == 200 and root_update.json()["data"]["applied"] is True
        assert (await root.get(ME)).json()["data"]["display_name"] == "总控管理员"
        root_id = (await root.get(ME)).json()["data"]["id"]
        root_history = (await root.get(f"{USERS}/{root_id}/profile-history")).json()["data"]
        assert len(root_history) == 1 and root_history[0]["change_source"] == "admin_edit"
