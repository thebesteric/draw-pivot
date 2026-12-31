import asyncio
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from anyio import to_thread
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid_utils.compat import uuid7

from backend.core.config import Settings, get_settings
from backend.core.security import ROOT_USERNAME, passwords, token_digest
from backend.core.tokens import TokenPair, TokenService
from backend.repositories.rbac_repository import RbacRepository
from backend.repositories.user_repository import UserRepository
from backend.schemas.auth import (
    Credentials,
    CurrentProfile,
    PasswordChange,
    Profile,
    ProfileChangeRequestInfo,
    SelfProfileResult,
    SelfProfileUpdate,
)
from backend.services.errors import Conflict, Forbidden, NotFound, Unauthorized
from backend.storage.avatars import AvatarStore
from backend.storage.schema import ProfileChangeRequest, Session, User

# 未注册的用户名也执行一次密码校验。
DUMMY_HASH = passwords.hash(secrets.token_urlsafe(32))


def to_profile_request_info(
    request: ProfileChangeRequest, applicant: User, reviewer: User | None = None
) -> ProfileChangeRequestInfo:
    """将资料变更 ORM 记录组装为接口输出模型，保留变更前后快照与审核人名称。"""
    reviewer_name = (reviewer.display_name or reviewer.username) if reviewer else None
    return ProfileChangeRequestInfo(
        id=request.id,
        user_id=request.user_id,
        username=applicant.username,
        change_source=request.change_source,
        previous_display_name=request.previous_display_name,
        previous_phone=request.previous_phone,
        current_display_name=applicant.display_name,
        current_phone=applicant.phone,
        avatar_key=applicant.avatar_key,
        requested_display_name=request.requested_display_name,
        requested_phone=request.requested_phone,
        status=request.status,
        review_note=request.review_note,
        created_at=request.created_at,
        reviewed_at=request.reviewed_at,
        reviewed_by_name=reviewer_name,
    )


class AuthService:
    """管理账号创建、登录验证、个人资料维护及会话生命周期。"""

    def __init__(self, db: AsyncSession, settings: Settings | None = None):
        """让账号查询和会话写入共用当前数据库会话。"""
        self.db = db
        self.users = UserRepository(db)
        self.settings = settings or get_settings()
        self.tokens = TokenService(self.settings)
        self.avatars = AvatarStore(self.settings)

    async def create_user(
        self,
        username: str,
        password: str,
        *,
        display_name: str | None = None,
        phone: str | None = None,
    ) -> Profile:
        """创建普通账号，拒绝使用保留用户名及其大小写变体。"""
        username = username.strip()
        # 即使数据库中还没有 root，也不允许管理接口抢先注册保留账号。
        if username.casefold() == ROOT_USERNAME:
            raise Conflict("USERNAME_RESERVED", "The root username is reserved for the local command.")
        return await self._create_account(username, password, display_name=display_name, phone=phone)

    async def create_root(self, password: str) -> Profile:
        """供本地命令显式创建 root，已存在时拒绝覆盖密码或提升原账号。"""
        return await self._create_account(ROOT_USERNAME, password)

    async def _create_account(
        self,
        username: str,
        password: str,
        *,
        display_name: str | None = None,
        phone: str | None = None,
    ) -> Profile:
        """原子写入密码哈希、公开资料和初始管理标记，以唯一约束处理并发创建。"""
        password_hash = await asyncio.to_thread(passwords.hash, password)
        user = User(
            username=username,
            display_name=display_name,
            phone=phone,
            password_hash=password_hash,
            is_admin=username == ROOT_USERNAME,
        )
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
        """在登录或获取本人资料时加载最新资源及最近一次资料修改申请。"""
        rbac = RbacRepository(self.db)
        resources = await rbac.resources(user.id)
        latest = await rbac.latest_profile_request(user.id)
        latest_info = to_profile_request_info(*latest) if latest else None
        return CurrentProfile(**user.model_dump(), resources=resources, latest_profile_request=latest_info)

    async def update_my_profile(self, actor: Profile, data: SelfProfileUpdate) -> SelfProfileResult:
        """更新本人姓名和手机号：管理员直接生效，普通用户生成或更新待管理员审核的申请。"""
        user = await self.users.lock_user(actor.id)
        if not user or not user.is_active:
            raise Unauthorized("SESSION_REQUIRED", "A valid session is required.")
        if user.display_name == data.display_name and user.phone == data.phone:
            raise Conflict("PROFILE_UNCHANGED", "No changes to display name or phone.")

        rbac = RbacRepository(self.db)
        now = datetime.now(UTC)
        # 管理员（含 root）无须上级审批，直接落盘并留存变更历史。
        if user.is_admin:
            previous_name, previous_phone = user.display_name, user.phone
            user.display_name = data.display_name
            user.phone = data.phone
            await rbac.cancel_pending_profile_requests(user.id, now, "管理员已直接更新个人资料")
            self.db.add(
                ProfileChangeRequest(
                    user_id=user.id,
                    change_source="admin_edit",
                    previous_display_name=previous_name,
                    previous_phone=previous_phone,
                    requested_display_name=data.display_name,
                    requested_phone=data.phone,
                    status="approved",
                    reviewed_by=user.id,
                    reviewed_at=now,
                    review_note="管理员更新个人资料",
                )
            )
            result = Profile.model_validate(user)
            await self.db.commit()
            return SelfProfileResult(applied=True, profile=result, request=None)

        # 普通用户至多保留一条待审核申请，重复提交时覆盖原申请内容并刷新变更前快照。
        pending = await rbac.pending_profile_request(user.id, for_update=True)
        if pending:
            pending.previous_display_name = user.display_name
            pending.previous_phone = user.phone
            pending.requested_display_name = data.display_name
            pending.requested_phone = data.phone
            pending.created_at = now
        else:
            pending = ProfileChangeRequest(
                user_id=user.id,
                change_source="self_request",
                previous_display_name=user.display_name,
                previous_phone=user.phone,
                requested_display_name=data.display_name,
                requested_phone=data.phone,
                status="pending",
            )
            self.db.add(pending)
        await self.db.flush()
        request_info = to_profile_request_info(pending, user)
        profile = Profile.model_validate(user)
        await self.db.commit()
        return SelfProfileResult(applied=False, profile=profile, request=request_info)

    async def withdraw_my_profile_request(self, actor: Profile) -> None:
        """普通用户撤回本人尚未审核的姓名与手机号修改申请。"""
        user = await self.users.lock_user(actor.id)
        if not user or not user.is_active:
            raise Unauthorized("SESSION_REQUIRED", "A valid session is required.")
        cancelled = await RbacRepository(self.db).cancel_pending_profile_requests(
            user.id, datetime.now(UTC), "用户主动撤回"
        )
        if not cancelled:
            raise NotFound("PROFILE_REQUEST_NOT_FOUND", "No pending profile change request found.")
        await self.db.commit()

    async def update_my_avatar(self, actor: Profile, filename: str, stream: BinaryIO) -> Profile:
        """用户自助上传或更换本人头像，无需审核，数据库提交后再回收旧头像文件。"""
        new_key = await to_thread.run_sync(self.avatars.save, uuid7(), filename, stream)
        old_key: str | None = None
        try:
            user = await self.users.lock_user(actor.id)
            if not user or not user.is_active:
                raise Unauthorized("SESSION_REQUIRED", "A valid session is required.")
            old_key = user.avatar_key
            user.avatar_key = new_key
            result = Profile.model_validate(user)
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            await to_thread.run_sync(self.avatars.discard, new_key)
            raise
        if old_key and old_key != new_key:
            await to_thread.run_sync(self.avatars.discard, old_key)
        return result

    async def delete_my_avatar(self, actor: Profile) -> Profile:
        """清除本人头像并恢复默认首字徽章，提交成功后清理磁盘文件。"""
        user = await self.users.lock_user(actor.id)
        if not user or not user.is_active:
            raise Unauthorized("SESSION_REQUIRED", "A valid session is required.")
        old_key = user.avatar_key
        user.avatar_key = None
        result = Profile.model_validate(user)
        await self.db.commit()
        if old_key:
            await to_thread.run_sync(self.avatars.discard, old_key)
        return result

    async def read_avatar(self, user_id: UUID) -> tuple[Path, str]:
        """校验目标用户的头像存储键与物理文件存在性，返回安全路径及媒体类型。"""
        user = await self.db.get(User, user_id)
        if not user or not user.avatar_key:
            raise NotFound("AVATAR_NOT_FOUND", "The user has no avatar.")
        path = self.avatars.path(user.avatar_key)
        if not path.is_file():
            raise NotFound("AVATAR_NOT_FOUND", "Avatar file is missing.")
        return path, self.avatars.media_type(user.avatar_key)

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
