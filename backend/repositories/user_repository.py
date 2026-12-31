from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update

from backend.repositories.base import Repository
from backend.storage.schema import Session, User


class UserRepository(Repository):
    """封装用户查询、会话验证及撤销会话所需的加锁查询。"""

    async def by_username(self, username: str) -> User | None:
        """按用户名精确查找账号，未找到时返回空值。"""
        return await self.db.scalar(select(User).where(User.username == username))

    async def lock_user(self, user_id: UUID, *, read: bool = False) -> User | None:
        """锁定并重读账号，登录和授权查询可共享读锁，密码和授权变更独占写锁。"""
        return await self.db.get(User, user_id, with_for_update={"read": read}, populate_existing=True)

    async def revoke_all(self, user_id: UUID, now: datetime) -> None:
        """修改密码后撤销该账号全部未注销会话。"""
        await self.db.execute(
            update(Session).where(Session.user_id == user_id, Session.revoked_at.is_(None)).values(revoked_at=now)
        )

    async def lock_accounts(self, actor_id: UUID, target_id: UUID) -> dict[UUID, User]:
        """按固定编号顺序锁定操作者和目标账号，避免相互操作时反向持锁。"""
        statement = (
            select(User)
            .where(User.id.in_((actor_id, target_id)))
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return {user.id: user for user in await self.db.scalars(statement)}

    async def authenticated(self, user_id: UUID, session_id: UUID, now: datetime) -> User | None:
        """核对 JWT 中的用户和会话归属，立即拦截已退出或停用的账号。"""
        return await self.db.scalar(
            select(User)
            .join(Session)
            .where(
                Session.id == session_id,
                Session.user_id == user_id,
                Session.revoked_at.is_(None),
                Session.expires_at > now,
                User.is_active.is_(True),
            )
        )

    async def lock_session(
        self, *, digest: str | None = None, identity: tuple[UUID, UUID] | None = None
    ) -> tuple[Session, User] | None:
        """使用刷新凭据或已验证的访问身份锁定会话，使刷新与退出串行执行。"""
        if identity:
            user_id, session_id = identity
            match = (Session.id == session_id) & (Session.user_id == user_id)
        elif digest:
            match = Session.token_hash == digest
        else:
            return None
        statement = (
            select(Session, User).join(User).where(match, Session.revoked_at.is_(None)).with_for_update(of=Session)
        )
        row = (await self.db.execute(statement)).one_or_none()
        return tuple(row) if row else None
