import asyncio
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings, get_settings
from backend.core.security import ROOT_USERNAME, passwords, token_digest
from backend.core.tokens import TokenPair, TokenService
from backend.repositories.rbac_repository import RbacRepository
from backend.repositories.user_repository import UserRepository
from backend.schemas.auth import Credentials, CurrentProfile, PasswordChange, Profile
from backend.services.errors import Conflict, Forbidden, Unauthorized
from backend.storage.schema import Session, User

# 未注册的用户名也执行一次密码校验。
DUMMY_HASH = passwords.hash(secrets.token_urlsafe(32))


class AuthService:
    """管理账号创建、登录验证及会话生命周期。"""

    def __init__(self, db: AsyncSession, settings: Settings | None = None):
        """让账号查询和会话写入共用当前数据库会话。"""
        self.db = db
        self.users = UserRepository(db)
        self.settings = settings or get_settings()
        self.tokens = TokenService(self.settings)

    async def create_user(self, username: str, password: str) -> Profile:
        """创建普通账号，拒绝使用保留用户名及其大小写变体。"""
        username = username.strip()
        # 即使数据库中还没有 root，也不允许管理接口抢先注册保留账号。
        if username.casefold() == ROOT_USERNAME:
            raise Conflict("USERNAME_RESERVED", "The root username is reserved for the local command.")
        return await self._create_account(username, password)

    async def create_root(self, password: str) -> Profile:
        """供本地命令显式创建 root，已存在时拒绝覆盖密码或提升原账号。"""
        return await self._create_account(ROOT_USERNAME, password)

    async def _create_account(self, username: str, password: str) -> Profile:
        """原子写入密码哈希和初始管理标记，以唯一约束处理并发创建。"""
        password_hash = await asyncio.to_thread(passwords.hash, password)
        user = User(username=username, password_hash=password_hash, is_admin=username == ROOT_USERNAME)
        self.users.add(user)
        try:
            await self.db.flush()
            profile = Profile.model_validate(user)
            await self.db.commit()
            return profile
        except IntegrityError as exc:
            await self.db.rollback()
            if getattr(exc.orig, "sqlstate", None) == "23505":
                raise Conflict("USERNAME_TAKEN", "The username is already taken.") from exc
            raise

    async def profile(self, user: Profile) -> CurrentProfile:
        """仅在登录或获取本人资料时加载资源，授权变化无需重新签发令牌。"""
        resources = await RbacRepository(self.db).resources(user.id)
        return CurrentProfile(**user.model_dump(), resources=resources)

    async def change_password(self, actor: Profile, data: PasswordChange) -> None:
        """校验本人当前密码，在同一事务中更新密码并撤销所有旧会话。"""
        # 锁定用户直到撤销完成，并发登录必须重新核对密码哈希。
        user = await self.users.lock_user(actor.id)
        current = data.current_password.get_secret_value()
        if not user or not user.is_active or not await asyncio.to_thread(passwords.verify, current, user.password_hash):
            raise Forbidden("WRONG_PASSWORD", "Invalid current password.")
        new = data.new_password.get_secret_value()
        if current == new:
            raise Conflict("PASSWORD_UNCHANGED", "The new password must differ from the current password.")
        await self.replace_password(user, new)
        await self.db.commit()

    async def replace_password(self, user: User, password: str) -> None:
        """调用方已鉴权并锁定目标账号，在其事务内更新哈希并撤销全部会话。"""
        user.password_hash = await asyncio.to_thread(passwords.hash, password)
        await self.users.revoke_all(user.id, datetime.now(UTC))

    async def login(self, data: Credentials) -> tuple[CurrentProfile, TokenPair]:
        """校验凭据后建立独立会话，并签发首次访问和刷新令牌。"""
        user = await self.users.by_username(data.username.strip())
        # 密码校验占用 CPU，放到工作线程中以免阻塞其他请求。
        valid = await asyncio.to_thread(
            passwords.verify,
            data.password.get_secret_value(),
            user.password_hash if user else DUMMY_HASH,
        )
        if not user or not user.is_active or not valid:
            raise Unauthorized("INVALID_CREDENTIALS", "Invalid username or password.")

        # 密码校验期间可能发生改密。共享锁与改密互斥，避免旧密码在撤销后创建会话。
        verified_hash = user.password_hash
        user = await self.users.lock_user(user.id, read=True)
        if not user or not user.is_active or user.password_hash != verified_hash:
            raise Unauthorized("INVALID_CREDENTIALS", "Invalid username or password.")
        self.db.info["audit_actor"] = user.username
        profile = await self.profile(Profile.model_validate(user))
        refresh = self.tokens.new_refresh_token()
        ttl = timedelta(minutes=self.settings.jwt_refresh_token_expire_minutes)
        session = Session(
            token_hash=token_digest(refresh),
            user_id=user.id,
            expires_at=datetime.now(UTC) + ttl,
        )
        self.users.add(session)
        # 先取得数据库写入时生成的会话编号，签发失败时仍可回滚会话。
        await self.db.flush()
        pair = self.tokens.issue(user.id, session.id, refresh, session.expires_at)
        await self.db.commit()
        return profile, pair

    async def refresh(self, token: str | None) -> TokenPair:
        """一次性消费刷新令牌，轮换凭据但保留首次登录时确定的到期时间。"""
        # 持锁到新摘要提交，阻止并发请求重复使用同一刷新凭据。
        row = await self.users.lock_session(digest=self.tokens.refresh_digest(token))
        if not row:
            raise Unauthorized("SESSION_REQUIRED", "A valid refresh token is required.")
        session, user = row
        if not user.is_active or session.expires_at <= datetime.now(UTC):
            raise Unauthorized("SESSION_REQUIRED", "The session is no longer active.")

        self.db.info["audit_actor"] = user.username
        refresh = self.tokens.new_refresh_token()
        session.token_hash = token_digest(refresh)
        pair = self.tokens.issue(user.id, session.id, refresh, session.expires_at)
        await self.db.commit()
        return pair

    async def current_user(self, token: str | None) -> Profile:
        """校验会话并设置本次请求的审计操作人，无有效会话时拒绝访问。"""
        identity = self.tokens.verify(token)
        if identity:
            user = await self.users.authenticated(*identity, datetime.now(UTC))
            if user:
                self.db.info["audit_actor"] = user.username
                return Profile.model_validate(user)
        raise Unauthorized("SESSION_REQUIRED", "A valid session is required.")

    async def logout(self, token: str) -> None:
        """持访问令牌或刷新令牌撤销当前会话，重复退出不重复写入。"""
        digest = self.tokens.refresh_digest(token)
        identity = None if digest else self.tokens.verify(token)
        if not identity and not digest:
            raise Unauthorized("SESSION_REQUIRED", "A valid bearer token is required.")
        row = await self.users.lock_session(identity=identity, digest=digest)
        if row:
            session, user = row
            self.db.info["audit_actor"] = user.username
            session.revoked_at = datetime.now(UTC)
            await self.db.commit()
