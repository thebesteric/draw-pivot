"""系统与个人字体的归属、权限、配额和物理文件生命周期。"""

from threading import BoundedSemaphore
from typing import BinaryIO
from uuid import UUID

from agile.utils import LogHelper
from anyio import to_thread
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid_utils.compat import uuid7

from backend.adapters.cad.reader import DwgReader
from backend.core.config import Settings
from backend.repositories.font_repository import FontRepository
from backend.repositories.user_repository import UserRepository
from backend.schemas.auth import Profile
from backend.schemas.fonts import FontInfo, FontUpdate, PersonalFonts
from backend.services.errors import Conflict, Forbidden, InvalidMaterial, NotFound, StorageUnavailable, UploadTooLarge
from backend.storage.fonts import FontStore, font_name
from backend.storage.schema import CadFont, CadFontScope

logger = LogHelper.get_logger(title="[CAD-FONTS]")
_slots = BoundedSemaphore(2)


async def initialize_fonts(db: AsyncSession, settings: Settings) -> None:
    """只把配置目录中的文件登记到系统范围，个人上传不会因重启而公开。"""
    repo = FontRepository(db)
    store = FontStore(settings)
    async with db.begin():
        known = {scope.font_name for scope, _ in await repo.entries()}
        try:
            discovered = await to_thread.run_sync(store.discover, known)
        except OSError:
            logger.warning("无法读取预置字体目录")
            return
        if discovered:
            await repo.lock_catalog()
            known = {scope.font_name for scope, _ in await repo.entries()}
            for item in discovered:
                if item["file_name"] in known:
                    continue
                font = await repo.by_digest(item["sha256"])
                if not font:
                    font = CadFont(**item)
                    db.add(font)
                    await db.flush()
                await repo.attach(font, item["file_name"], None, False)
    logger.info("字体目录同步完成 discovered=%s", len(discovered))


class FontService:
    """系统目录仅管理员写入，个人目录只允许认证主体操作本人记录。"""

    def __init__(self, db: AsyncSession, actor: Profile, settings: Settings, *, personal: bool = False):
        """目录由服务端路由选择，绝不接受请求传入的目标用户编号。"""
        if not personal and not actor.is_admin:
            raise Forbidden("ADMIN_REQUIRED", "Administrator access is required.")
        self.actor = actor
        self.owner = actor.id if personal else None
        self.db = db
        self.repo = FontRepository(db)
        self.store = FontStore(settings)
        self.reader = DwgReader(settings)
        self.quota = settings.cad_personal_font_mb * 1024 * 1024

    async def _authorize(self) -> None:
        """在提交前锁定并复核账号状态和管理权限。"""
        actor = await UserRepository(self.db).lock_user(self.actor.id, read=True)
        if not actor or not actor.is_active or (self.owner is None and not actor.is_admin):
            raise Forbidden("FONT_ACCESS", "Font operation is not allowed.")

    @staticmethod
    def _info(scope: CadFontScope, font: CadFont) -> FontInfo:
        """只展示当前归属的名称和授权声明，不暴露首位上传者的信息。"""
        return FontInfo(
            id=scope.id,
            file_name=scope.font_name,
            font_type=font.font_type,
            scope_type=scope.scope_type,
            size_bytes=font.size_bytes,
            sha256=font.sha256,
            source=font.source if scope.scope_type == "SYSTEM" else "upload",
            license_confirmed=scope.license_confirmed,
            is_enabled=scope.is_enabled and font.is_enabled,
            is_blocked=not font.is_enabled,
        )

    async def list_fonts(self) -> list[FontInfo]:
        """列出系统字体，个人接口同时列出自己的字体。"""
        return [self._info(scope, font) for scope, font in await self.repo.entries(self.owner, include_system=True)]

    async def personal_fonts(self) -> PersonalFonts:
        """统计本人用量，停用的个人字体仍占用配额。"""
        items = await self.list_fonts()
        return PersonalFonts(
            items=items, used_bytes=sum(i.size_bytes for i in items if i.scope_type == "USER"), quota_bytes=self.quota
        )

    def _discard(self, path) -> None:
        """只清理服务端生成的上传副本，清理失败不覆盖已提交的结果。"""
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("清理字体副本失败 actor_id=%s", self.actor.id)

    async def upload(self, name: str, stream: BinaryIO, confirmed: bool) -> FontInfo:
        """先试绘再进入去重事务，相同内容只增加本人归属，不复用他人的授权。"""
        if not confirmed:
            raise InvalidMaterial("FONT_LICENSE", "Font usage confirmation is required.")
        name = font_name(name)
        if not _slots.acquire(blocking=False):
            raise StorageUnavailable("FONT_BUSY", "Font validation is busy.")
        temporary = None
        try:
            candidate = await to_thread.run_sync(self.store.save, uuid7(), name, stream)
            temporary = self.store.path(candidate)
            await to_thread.run_sync(self.reader.check_font, temporary, candidate.sha256)
            await self._authorize()
            await self.repo.lock_catalog()
            current = await self.repo.entries(self.owner)
            if any(scope.font_name == name or row.sha256 == candidate.sha256 for scope, row in current):
                raise Conflict("FONT_EXISTS", "Font already registered in this library.")
            if self.owner and sum(row.size_bytes for _, row in current) + candidate.size_bytes > self.quota:
                raise UploadTooLarge("FONT_QUOTA", "Personal font quota exceeded.")
            existing = await self.repo.by_digest(candidate.sha256)
            if existing and not existing.is_enabled:
                raise Forbidden("FONT_BLOCKED", "Font has been disabled globally.")
            if existing is None:
                self.db.add(candidate)
                await self.db.flush()
            font = existing or candidate
            scope = await self.repo.attach(font, name, self.owner, True)
            result = self._info(scope, font)
            await self.db.commit()
            if existing is None:
                temporary = None
            logger.info("登记字体 actor_id=%s scope_id=%s scope=%s", self.actor.id, result.id, result.scope_type)
            return result
        except IntegrityError as exc:
            await self.db.rollback()
            raise Conflict("FONT_EXISTS", "Font already registered.") from exc
        finally:
            _slots.release()
            if temporary:
                self._discard(temporary)

    async def _locked(self, entry_id: UUID):
        """统一校验修改与删除的范围，不向调用者泄露其他人的记录是否存在。"""
        await self._authorize()
        pair = await self.repo.lock(entry_id, self.owner)
        if pair is None:
            raise NotFound("FONT_NOT_FOUND", "Unknown font.")
        return pair

    async def update(self, font_id: UUID, data: FontUpdate) -> FontInfo:
        """个人开关只影响自己，管理员停用系统文件时也禁止通过个人副本绕过。"""
        scope, font = await self._locked(font_id)
        if data.is_enabled:
            if self.owner and not font.is_enabled:
                raise Forbidden("FONT_BLOCKED", "Font has been disabled globally.")
            if not (scope.license_confirmed or data.license_confirmed):
                raise InvalidMaterial("FONT_LICENSE", "Font usage confirmation is required.")
            await to_thread.run_sync(self.reader.check_font, self.store.path(font), font.sha256)
            scope.license_confirmed = True
        scope.is_enabled = data.is_enabled
        if self.owner is None:
            font.is_enabled = data.is_enabled
        result = self._info(scope, font)
        await self.db.commit()
        logger.info("更新字体状态 actor_id=%s scope_id=%s enabled=%s", self.actor.id, font_id, result.is_enabled)
        return result

    async def remove(self, font_id: UUID) -> None:
        """只能移除本人绑定，最后一处引用提交删除后再回收上传副本。"""
        if self.owner is None:
            raise Forbidden("FONT_ACCESS", "Personal library required.")
        await self.repo.lock_catalog()
        scope, font = await self._locked(font_id)
        path = self.store.path(font)
        discard = await self.repo.detach(scope, font)
        await self.db.commit()
        if discard:
            self._discard(path)
        logger.info("移除个人字体 actor_id=%s scope_id=%s", self.actor.id, font_id)
