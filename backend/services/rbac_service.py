"""系统账号、角色、资源、直接授权和资料审核的业务规则。"""

from datetime import UTC, datetime
from typing import BinaryIO
from uuid import UUID

from agile.utils import LogHelper
from anyio import to_thread
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid_utils.compat import uuid7

from backend.core.config import Settings, get_settings
from backend.core.security import ROOT_USERNAME
from backend.domain.resources import BUSINESS_RESOURCES
from backend.repositories.rbac_repository import RbacRepository
from backend.repositories.user_repository import UserRepository
from backend.schemas.auth import Profile, ProfileChangeRequestInfo
from backend.schemas.rbac import (
    PasswordReset,
    ProfileReviewDecision,
    ResourceCreate,
    ResourceInfo,
    RoleCreate,
    RoleGrants,
    RoleInfo,
    UserCreate,
    UserGrants,
    UserProfileUpdate,
    UserSummary,
)
from backend.services.auth_service import AuthService, to_profile_request_info
from backend.services.errors import Conflict, Forbidden, NotFound
from backend.storage.avatars import AvatarStore
from backend.storage.schema import ProfileChangeRequest, Resource, Role, RoleResource, User

logger = LogHelper.get_logger(title="[RBAC]")


async def initialize_resources(db: AsyncSession) -> None:
    """启动时仅补齐缺失业务资源，不创建账号、角色或授权，也不覆盖已有配置。"""
    repo = RbacRepository(db)
    # 数据库唯一约束处理并发启动，整批新增记录在同一事务提交。
    async with db.begin():
        added = await repo.add_missing_resources([item.model_dump(mode="json") for item in BUSINESS_RESOURCES])
        # 名称也有唯一约束。同名异标识时保留业务记录并报告缺失项，不能挪用既有授权。
        if added < len(BUSINESS_RESOURCES):
            keys = await repo.resource_keys()
            for item in BUSINESS_RESOURCES:
                if (item.resource_type, item.resource_value) not in keys:
                    logger.warning("资源名称冲突，跳过登记 type=%s value=%s", item.resource_type, item.resource_value)
    logger.info("工作台资源同步完成 added=%s", added)


class RbacService:
    """以管理身份保护后台操作，业务角色和资源不能提升管理身份。"""

    def __init__(self, db: AsyncSession, actor: Profile, settings: Settings | None = None):
        """绑定通过会话验证的当前用户，所有写入共用其请求事务。"""
        self.db = db
        self.actor = actor
        self.settings = settings or get_settings()
        self.repo = RbacRepository(db)
        self.users = UserRepository(db)
        self.avatars = AvatarStore(self.settings)

    def _require_admin(self) -> None:
        """只认本次认证从数据库读取的管理身份，不采信令牌中的角色或前端参数。"""
        if not self.actor.is_admin:
            raise Forbidden("ADMIN_REQUIRED", "Administrator access is required.")

    async def _require_admin_write(self) -> None:
        """写入前共享锁定管理员，防止降权与管理操作交错提交。"""
        self._require_admin()
        actor = await self.users.lock_user(self.actor.id, read=True)
        if not actor or not actor.is_admin or not actor.is_active:
            raise Forbidden("ADMIN_REQUIRED", "An active administrator is required.")

    async def _target(self, user_id: UUID, *, root_only: bool = False) -> User:
        """按同一顺序锁定双方后复核身份，普通管理员只能管理其他普通账号。"""
        self._require_admin()
        if root_only and self.actor.username != ROOT_USERNAME:
            raise Forbidden("ROOT_REQUIRED", "Only root may change administrator status.")
        # 必须使用锁内的最新状态，避免管理员被降权或目标被提升后仍按旧身份写入。
        accounts = await self.users.lock_accounts(self.actor.id, user_id)
        actor, target = accounts.get(self.actor.id), accounts.get(user_id)
        if not actor or not actor.is_admin or not actor.is_active:
            raise Forbidden("ADMIN_REQUIRED", "An active administrator is required.")
        if not target:
            raise NotFound("USER_NOT_FOUND", "The user does not exist.")
        if target.username == ROOT_USERNAME or actor.id == target.id:
            raise Forbidden("ACCOUNT_PROTECTED", "This account cannot be managed here.")
        if (root_only or target.is_admin) and actor.username != ROOT_USERNAME:
            raise Forbidden("ROOT_REQUIRED", "Only root may manage other administrators.")
        return target

    async def set_admin(self, user_id: UUID, is_admin: bool) -> Profile:
        """仅 root 可授予或撤销管理员身份，身份变化与注销目标会话原子提交。"""
        target = await self._target(user_id, root_only=True)
        # 身份不变时保持幂等，避免重复提交导致刚登录的用户再次掉线。
        if target.is_admin != is_admin:
            target.is_admin = is_admin
            await self.users.revoke_all(user_id, datetime.now(UTC))
        result = Profile.model_validate(target)
        await self.db.commit()
        logger.info("更新管理员身份 actor_id=%s user_id=%s is_admin=%s", self.actor.id, user_id, is_admin)
        return result

    async def reset_password(self, user_id: UUID, data: PasswordReset) -> None:
        """在管理权限检查后重置目标密码，同时撤销原有全部会话。"""
        target = await self._target(user_id)
        await AuthService(self.db, self.settings).replace_password(target, data.new_password.get_secret_value())
        await self.db.commit()
        logger.info("重置密码并撤销会话 actor_id=%s user_id=%s", self.actor.id, user_id)

    async def list_users(self) -> list[UserSummary]:
        """向管理员展示账号资料、管理身份、关联角色及待审申请标记。"""
        self._require_admin()
        users = await self.repo.users()
        roles_map = await self.repo.user_roles_map()
        pending_users = await self.repo.pending_request_user_ids()
        result: list[UserSummary] = []
        for user in users:
            entries = roles_map.get(user.id, [])
            result.append(
                UserSummary(
                    id=user.id,
                    username=user.username,
                    display_name=user.display_name,
                    phone=user.phone,
                    avatar_key=user.avatar_key,
                    is_admin=user.is_admin,
                    is_active=user.is_active,
                    role_ids=[role_id for role_id, _ in entries],
                    role_names=[role_name for _, role_name in entries],
                    has_pending_request=user.id in pending_users,
                )
            )
        return result

    async def create_user(self, data: UserCreate) -> Profile:
        """核对创建权限后创建普通账号，可附带可选的姓名和手机号。"""
        await self._require_admin_write()
        user = await AuthService(self.db, self.settings).create_user(
            data.username,
            data.password.get_secret_value(),
            display_name=data.display_name,
            phone=data.phone,
        )
        logger.info("创建账号 actor_id=%s user_id=%s", self.actor.id, user.id)
        return user

    async def update_user_profile(self, user_id: UUID, data: UserProfileUpdate) -> Profile:
        """管理员直接更新目标用户的姓名与手机号，记录变更历史并作废遗留的待审核申请。"""
        target = await self._target(user_id)
        now = datetime.now(UTC)
        changed = target.display_name != data.display_name or target.phone != data.phone
        previous_name, previous_phone = target.display_name, target.phone
        target.display_name = data.display_name
        target.phone = data.phone
        # 避免旧的待审核申请在管理员修改后又被误点通过而覆盖新资料。
        await self.repo.cancel_pending_profile_requests(target.id, now, "管理员已直接更新资料")
        if changed:
            self.db.add(
                ProfileChangeRequest(
                    user_id=target.id,
                    change_source="admin_edit",
                    previous_display_name=previous_name,
                    previous_phone=previous_phone,
                    requested_display_name=data.display_name,
                    requested_phone=data.phone,
                    status="approved",
                    reviewed_by=self.actor.id,
                    reviewed_at=now,
                    review_note="管理员后台编辑资料",
                )
            )
        result = Profile.model_validate(target)
        await self.db.commit()
        logger.info("管理员更新用户资料 actor_id=%s user_id=%s", self.actor.id, user_id)
        return result

    async def update_user_avatar(self, user_id: UUID, filename: str, stream: BinaryIO) -> Profile:
        """管理员为目标用户上传或替换头像，提交成功后清理旧头像文件。"""
        self._require_admin()
        new_key = await to_thread.run_sync(self.avatars.save, uuid7(), filename, stream)
        old_key: str | None = None
        try:
            target = await self._target(user_id)
            old_key = target.avatar_key
            target.avatar_key = new_key
            result = Profile.model_validate(target)
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            await to_thread.run_sync(self.avatars.discard, new_key)
            raise
        if old_key and old_key != new_key:
            await to_thread.run_sync(self.avatars.discard, old_key)
        logger.info("管理员更新用户头像 actor_id=%s user_id=%s", self.actor.id, user_id)
        return result

    async def delete_user_avatar(self, user_id: UUID) -> Profile:
        """管理员清除目标用户头像并恢复默认首字徽章。"""
        target = await self._target(user_id)
        old_key = target.avatar_key
        target.avatar_key = None
        result = Profile.model_validate(target)
        await self.db.commit()
        if old_key:
            await to_thread.run_sync(self.avatars.discard, old_key)
        logger.info("管理员清除用户头像 actor_id=%s user_id=%s", self.actor.id, user_id)
        return result

    async def list_profile_requests(self) -> list[ProfileChangeRequestInfo]:
        """向管理员列出姓名与手机号修改审核队列，待审核优先展示。"""
        self._require_admin()
        rows = await self.repo.list_profile_requests()
        return [to_profile_request_info(req, applicant, reviewer) for req, applicant, reviewer in rows]

    async def list_user_profile_history(self, user_id: UUID) -> list[ProfileChangeRequestInfo]:
        """按用户维度查询完整的姓名与手机号变更及审核历史。"""
        self._require_admin()
        target = await self.db.get(User, user_id)
        if not target:
            raise NotFound("USER_NOT_FOUND", "The user does not exist.")
        rows = await self.repo.list_profile_requests(user_id=user_id)
        return [to_profile_request_info(req, applicant, reviewer) for req, applicant, reviewer in rows]

    async def review_profile_request(
        self, request_id: UUID, decision: ProfileReviewDecision
    ) -> ProfileChangeRequestInfo:
        """在同一事务中审核用户资料修改申请，通过时保留变更前快照并更新目标资料。"""
        self._require_admin()
        request = await self.repo.lock_profile_request(request_id)
        if not request:
            raise NotFound("PROFILE_REQUEST_NOT_FOUND", "The profile change request does not exist.")
        if request.status != "pending":
            raise Conflict("PROFILE_REQUEST_HANDLED", "The profile change request has already been handled.")
        # 按统一加锁顺序复核管理员身份与目标归属，防止越权审批。
        target = await self._target(request.user_id)
        now = datetime.now(UTC)
        request.previous_display_name = target.display_name
        request.previous_phone = target.phone
        request.status = "approved" if decision.approved else "rejected"
        request.reviewed_by = self.actor.id
        request.reviewed_at = now
        request.review_note = decision.review_note
        if decision.approved:
            target.display_name = request.requested_display_name
            target.phone = request.requested_phone
        reviewer = await self.db.get(User, self.actor.id)
        result = to_profile_request_info(request, target, reviewer)
        await self.db.commit()
        logger.info(
            "完成用户资料审核 actor_id=%s request_id=%s approved=%s",
            self.actor.id,
            request_id,
            decision.approved,
        )
        return result

    async def list_resources(self) -> list[ResourceInfo]:
        """仅向授权管理员提供完整的资源目录。"""
        self._require_admin()
        return [ResourceInfo.model_validate(item) for item in await self.repo.resources()]

    async def create_resource(self, data: ResourceCreate) -> ResourceInfo:
        """登记可分配的业务资源。"""
        await self._require_admin_write()
        resource = Resource(**data.model_dump())
        await self._insert(resource, "RESOURCE_EXISTS")
        result = ResourceInfo.model_validate(resource)
        await self.db.commit()
        logger.info("登记资源 actor_id=%s resource_id=%s", self.actor.id, result.id)
        return result

    async def _insert(self, entity: Role | Resource, code: str) -> None:
        """在当前事务内取得新编号，以数据库唯一约束处理并发重名。"""
        self.repo.add(entity)
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise Conflict(code, "The name or resource key already exists.") from exc
            raise

    async def _validate_resources(self, ids: set[UUID]) -> None:
        """拒绝包含未知资源的整次写入。"""
        if not await self.repo.contains_all(Resource, ids):
            raise NotFound("RESOURCE_NOT_FOUND", "One or more resources do not exist.")

    async def list_roles(self) -> list[RoleInfo]:
        """获取业务角色目录、各角色分配的资源以及关联成员数量。"""
        self._require_admin()
        counts = await self.repo.role_user_counts()
        return [
            RoleInfo(
                id=role.id,
                role_name=role.role_name,
                role_desc=role.role_desc,
                resource_ids=ids,
                user_count=counts.get(role.id, 0),
            )
            for role, ids in await self.repo.roles()
        ]

    async def create_role(self, data: RoleCreate) -> RoleInfo:
        """在同一事务创建角色和其初始授权。"""
        await self._require_admin_write()
        await self._validate_resources(data.resource_ids)
        role = Role(role_name=data.role_name, role_desc=data.role_desc)
        await self._insert(role, "ROLE_EXISTS")
        result = RoleInfo(id=role.id, user_count=0, **data.model_dump())
        for resource_id in data.resource_ids:
            self.repo.add(RoleResource(role_id=role.id, resource_id=resource_id))
        await self.db.commit()
        logger.info("创建角色 actor_id=%s role_id=%s", self.actor.id, result.id)
        return result

    async def set_role_resources(self, role_id: UUID, data: RoleGrants) -> None:
        """串行替换指定业务角色的资源。"""
        await self._require_admin_write()
        # 先锁定角色再计算差集，并发请求只会留下其中一次完整提交的集合。
        role = await self.repo.lock_role(role_id)
        if not role:
            raise NotFound("ROLE_NOT_FOUND", "The role does not exist.")
        await self._validate_resources(data.resource_ids)
        await self.repo.replace_role_resources(role_id, data.resource_ids)
        await self.db.commit()
        logger.info("更新角色资源 actor_id=%s role_id=%s", self.actor.id, role_id)

    async def get_user_grants(self, user_id: UUID) -> UserGrants:
        """读取用户角色和直接资源，用于编辑授权。"""
        await self._target(user_id)
        roles, resources = await self.repo.user_grants(user_id)
        return UserGrants(role_ids=roles, resource_ids=resources)

    async def set_user_grants(self, user_id: UUID, data: UserGrants) -> None:
        """原子替换用户业务角色和直接授权，管理身份独立维护。"""
        await self._target(user_id)
        if not await self.repo.contains_all(Role, data.role_ids):
            raise NotFound("ROLE_NOT_FOUND", "One or more roles do not exist.")
        await self._validate_resources(data.resource_ids)
        await self.repo.replace_user_grants(user_id, data.role_ids, data.resource_ids)
        await self.db.commit()
        logger.info("更新用户授权 actor_id=%s user_id=%s", self.actor.id, user_id)
