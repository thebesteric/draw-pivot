"""系统账号、角色、资源和直接授权的业务规则。"""

from datetime import UTC, datetime
from uuid import UUID

from agile.utils import LogHelper
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.security import ROOT_USERNAME
from backend.domain.resources import BUSINESS_RESOURCES
from backend.repositories.rbac_repository import RbacRepository
from backend.repositories.user_repository import UserRepository
from backend.schemas.auth import Profile
from backend.schemas.rbac import (
    PasswordReset,
    ResourceCreate,
    ResourceInfo,
    RoleCreate,
    RoleGrants,
    RoleInfo,
    UserCreate,
    UserGrants,
)
from backend.services.auth_service import AuthService
from backend.services.errors import Conflict, Forbidden, NotFound
from backend.storage.schema import Resource, Role, RoleResource, User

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

    def __init__(self, db: AsyncSession, actor: Profile):
        """绑定通过会话验证的当前用户，所有写入共用其请求事务。"""
        self.db = db
        self.actor = actor
        self.repo = RbacRepository(db)
        self.users = UserRepository(db)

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
        await AuthService(self.db).replace_password(target, data.new_password.get_secret_value())
        await self.db.commit()
        logger.info("重置密码并撤销会话 actor_id=%s user_id=%s", self.actor.id, user_id)

    async def list_users(self) -> list[Profile]:
        """向管理员展示账号和管理身份。"""
        self._require_admin()
        return [Profile.model_validate(user) for user in await self.repo.users()]

    async def create_user(self, data: UserCreate) -> Profile:
        """核对创建权限后复用命令行的普通账号创建逻辑。"""
        await self._require_admin_write()
        user = await AuthService(self.db).create_user(data.username, data.password.get_secret_value())
        logger.info("创建账号 actor_id=%s user_id=%s", self.actor.id, user.id)
        return user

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
        """获取业务角色目录及各角色分配的资源。"""
        self._require_admin()
        return [
            RoleInfo(
                id=role.id,
                role_name=role.role_name,
                role_desc=role.role_desc,
                resource_ids=ids,
            )
            for role, ids in await self.repo.roles()
        ]

    async def create_role(self, data: RoleCreate) -> RoleInfo:
        """在同一事务创建角色和其初始授权。"""
        await self._require_admin_write()
        await self._validate_resources(data.resource_ids)
        role = Role(role_name=data.role_name, role_desc=data.role_desc)
        await self._insert(role, "ROLE_EXISTS")
        result = RoleInfo(id=role.id, **data.model_dump())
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
