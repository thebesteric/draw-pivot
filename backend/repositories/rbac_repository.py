"""系统权限和授权关系的持久化操作。"""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import load_only

from backend.repositories.base import Repository
from backend.storage.schema import Resource, Role, RoleResource, User, UserResource, UserRole


class RbacRepository(Repository):
    """封装资源合并查询、授权目标锁与关系写入，事务由服务控制。"""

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
        """按创建顺序列出账号，仅获取管理列表需要的公开字段。"""
        statement = select(User).options(load_only(User.id, User.username, User.is_admin)).order_by(User.id)
        return list(await self.db.scalars(statement))

    async def roles(self) -> list[tuple[Role, set[UUID]]]:
        """一次连接查询取得角色及资源编号，保留尚无资源的角色。"""
        rows = await self.db.execute(select(Role, RoleResource.resource_id).outerjoin(RoleResource).order_by(Role.id))
        grouped = defaultdict(set)
        for role, resource_id in rows:
            ids = grouped[role]
            if resource_id:
                ids.add(resource_id)
        return list(grouped.items())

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
