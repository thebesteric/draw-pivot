"""系统权限、账号公开资料与资料审核申请的持久化操作。"""

from collections import defaultdict
from datetime import datetime
from uuid import UUID

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased, load_only

from backend.repositories.base import Repository
from backend.storage.schema import (
    ProfileChangeRequest,
    Resource,
    Role,
    RoleResource,
    User,
    UserResource,
    UserRole,
)


class RbacRepository(Repository):
    """封装资源合并查询、授权目标锁与资料审核查询，事务由服务控制。"""

    async def add_missing_resources(self, rows: list[dict]) -> int:
        """仅插入不存在的资源，按清单顺序竞争唯一键，保留已有编号和授权关系。"""
        statement = insert(Resource).on_conflict_do_nothing().returning(Resource.id)
        return len((await self.db.scalars(statement, rows)).all())

    async def resource_keys(self) -> set[tuple[str, str]]:
        """读取资源标识，供启动检查区分已有资源与同名冲突。"""
        rows = await self.db.execute(select(Resource.resource_type, Resource.resource_value))
        return {(kind, value) for kind, value in rows}

    @staticmethod
    def _effective_ids(user_id: UUID):
        """在同一查询快照中合并直接授权和全部角色资源。"""
        direct = select(UserResource.resource_id).where(UserResource.user_id == user_id)
        inherited = (
            select(RoleResource.resource_id)
            .join(UserRole, UserRole.role_id == RoleResource.role_id)
            .where(UserRole.user_id == user_id)
        )
        return direct.union(inherited)

    async def has_resource(self, user_id: UUID, kind: str, value: str) -> bool:
        """鉴权只查询指定资源是否存在，避免为每次操作加载全部资源详情。"""
        match = select(Resource.id).where(
            Resource.resource_type == kind,
            Resource.resource_value == value,
            Resource.id.in_(self._effective_ids(user_id)),
        )
        return bool(await self.db.scalar(select(match.exists())))

    async def resources(self, user_id: UUID | None = None) -> list[Resource]:
        """按顺序返回资源目录，指定用户时仅返回其全部有效资源。"""
        statement = select(Resource).order_by(Resource.resource_type, Resource.resource_name, Resource.id)
        if user_id is not None:
            statement = statement.where(Resource.id.in_(self._effective_ids(user_id)))
        return list(await self.db.scalars(statement))

    async def users(self) -> list[User]:
        """按创建顺序列出账号，仅获取管理列表需要的公开资料字段。"""
        statement = (
            select(User)
            .options(
                load_only(
                    User.id,
                    User.username,
                    User.display_name,
                    User.phone,
                    User.avatar_key,
                    User.is_admin,
                    User.is_active,
                )
            )
            .order_by(User.id)
        )
        return list(await self.db.scalars(statement))

    async def user_roles_map(self) -> dict[UUID, list[tuple[UUID, str]]]:
        """批量查询全部用户的业务角色编号与名称，避免用户列表产生 N+1 查询。"""
        rows = await self.db.execute(
            select(UserRole.user_id, Role.id, Role.role_name)
            .join(Role, Role.id == UserRole.role_id)
            .order_by(Role.role_name, Role.id)
        )
        grouped: dict[UUID, list[tuple[UUID, str]]] = defaultdict(list)
        for user_id, role_id, role_name in rows:
            grouped[user_id].append((role_id, role_name))
        return grouped

    async def pending_request_user_ids(self) -> set[UUID]:
        """返回存在待审核资料修改申请的用户编号集合。"""
        rows = await self.db.scalars(
            select(ProfileChangeRequest.user_id).where(ProfileChangeRequest.status == "pending")
        )
        return set(rows)

    async def roles(self) -> list[tuple[Role, set[UUID]]]:
        """一次连接查询取得角色及资源编号，保留尚无资源的角色。"""
        rows = await self.db.execute(select(Role, RoleResource.resource_id).outerjoin(RoleResource).order_by(Role.id))
        grouped = defaultdict(set)
        for role, resource_id in rows:
            ids = grouped[role]
            if resource_id:
                ids.add(resource_id)
        return list(grouped.items())

    async def role_user_counts(self) -> dict[UUID, int]:
        """统计每个业务角色已关联的账号数量。"""
        rows = await self.db.execute(
            select(UserRole.role_id, func.count(UserRole.user_id)).group_by(UserRole.role_id)
        )
        return {role_id: int(count) for role_id, count in rows}

    async def latest_profile_request(self, user_id: UUID) -> tuple[ProfileChangeRequest, User, User | None] | None:
        """读取用户最近一条本人提交的资料修改申请及审核人，用于在个人资料中展示进度或驳回原因。"""
        reviewer = aliased(User)
        statement = (
            select(ProfileChangeRequest, User, reviewer)
            .join(User, User.id == ProfileChangeRequest.user_id)
            .outerjoin(reviewer, reviewer.id == ProfileChangeRequest.reviewed_by)
            .where(
                ProfileChangeRequest.user_id == user_id,
                ProfileChangeRequest.change_source == "self_request",
                ProfileChangeRequest.status != "cancelled",
            )
            .order_by(ProfileChangeRequest.created_at.desc(), ProfileChangeRequest.id.desc())
            .limit(1)
        )
        row = (await self.db.execute(statement)).one_or_none()
        return tuple(row) if row else None

    async def pending_profile_request(
        self, user_id: UUID, *, for_update: bool = False
    ) -> ProfileChangeRequest | None:
        """查找指定用户当前唯一一条待审核申请，写入前可加行锁。"""
        statement = select(ProfileChangeRequest).where(
            ProfileChangeRequest.user_id == user_id,
            ProfileChangeRequest.status == "pending",
        )
        if for_update:
            statement = statement.with_for_update()
        return await self.db.scalar(statement)

    async def cancel_pending_profile_requests(
        self, user_id: UUID, now: datetime, note: str | None = None
    ) -> int:
        """作废指定用户的待审核申请，防止旧申请在管理员直接编辑后覆盖新资料。"""
        statement = (
            update(ProfileChangeRequest)
            .where(ProfileChangeRequest.user_id == user_id, ProfileChangeRequest.status == "pending")
            .values(status="cancelled", reviewed_at=now, review_note=note)
            .returning(ProfileChangeRequest.id)
        )
        return len((await self.db.scalars(statement)).all())

    async def list_profile_requests(
        self, user_id: UUID | None = None
    ) -> list[tuple[ProfileChangeRequest, User, User | None]]:
        """按待审核优先、最新记录在前的顺序列出资料变更历史，可按单个用户过滤。"""
        reviewer = aliased(User)
        pending_first = case((ProfileChangeRequest.status == "pending", 0), else_=1)
        statement = (
            select(ProfileChangeRequest, User, reviewer)
            .join(User, User.id == ProfileChangeRequest.user_id)
            .outerjoin(reviewer, reviewer.id == ProfileChangeRequest.reviewed_by)
        )
        if user_id is not None:
            statement = statement.where(ProfileChangeRequest.user_id == user_id)
        statement = statement.order_by(
            pending_first, ProfileChangeRequest.created_at.desc(), ProfileChangeRequest.id.desc()
        )
        return [tuple(row) for row in (await self.db.execute(statement)).all()]

    async def lock_profile_request(self, request_id: UUID) -> ProfileChangeRequest | None:
        """锁定资料修改申请，串行化并发审批操作。"""
        return await self.db.get(ProfileChangeRequest, request_id, with_for_update=True, populate_existing=True)

    async def user_grants(self, user_id: UUID) -> tuple[set[UUID], set[UUID]]:
        """分别读取用户的角色和直接资源，调用方先锁定用户以获得一致快照。"""
        roles = await self.db.scalars(select(UserRole.role_id).where(UserRole.user_id == user_id))
        resources = await self.db.scalars(select(UserResource.resource_id).where(UserResource.user_id == user_id))
        return set(roles), set(resources)

    async def role_resources(self, role_id: UUID) -> set[UUID]:
        """读取单个角色已有的授权编号。"""
        return set(await self.db.scalars(select(RoleResource.resource_id).where(RoleResource.role_id == role_id)))

    async def contains_all(self, model: type[Role] | type[Resource], ids: set[UUID]) -> bool:
        """核对目标集合完整性，防止部分无效编号造成半成功。"""
        return not ids or set(await self.db.scalars(select(model.id).where(model.id.in_(ids)))) == ids

    async def lock_role(self, role_id: UUID) -> Role | None:
        """串行化同一角色的资源替换操作。"""
        return await self.db.get(Role, role_id, with_for_update=True)

    async def replace_role_resources(self, role_id: UUID, resource_ids: set[UUID]) -> None:
        """仅增删角色授权差集，保留未变化记录的审计信息。"""
        previous = await self.role_resources(role_id)
        if removed := previous - resource_ids:
            await self.db.execute(
                delete(RoleResource).where(RoleResource.role_id == role_id, RoleResource.resource_id.in_(removed))
            )
        for resource_id in resource_ids - previous:
            self.add(RoleResource(role_id=role_id, resource_id=resource_id))

    async def replace_user_grants(self, user_id: UUID, role_ids: set[UUID], resource_ids: set[UUID]) -> None:
        """在用户行锁保护下分别更新角色和直接资源的差集。"""
        roles, resources = await self.user_grants(user_id)
        if removed := roles - role_ids:
            await self.db.execute(delete(UserRole).where(UserRole.user_id == user_id, UserRole.role_id.in_(removed)))
        if removed := resources - resource_ids:
            await self.db.execute(
                delete(UserResource).where(UserResource.user_id == user_id, UserResource.resource_id.in_(removed))
            )
        for role_id in role_ids - roles:
            self.add(UserRole(user_id=user_id, role_id=role_id))
        for resource_id in resource_ids - resources:
            self.add(UserResource(user_id=user_id, resource_id=resource_id))
