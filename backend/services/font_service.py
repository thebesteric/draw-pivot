"""系统、项目与个人字体的归属、权限、配额和物理文件生命周期。"""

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
from backend.schemas.fonts import (
    FontBatchFailure,
    FontBatchRequest,
    FontBatchResult,
    FontInfo,
    FontUpdate,
    PersonalFonts,
    ProjectFonts,
)
from backend.services.errors import (
    Conflict,
    Forbidden,
    InvalidMaterial,
    NotFound,
    ServiceError,
    StorageUnavailable,
    UploadTooLarge,
)
from backend.services.project_service import ProjectService
from backend.services.workspace_service import WorkspaceService
from backend.storage.fonts import FontStore, font_name
from backend.storage.schema import CadFont, CadFontScope

logger = LogHelper.get_logger(title="[CAD-FONTS]")
_slots = BoundedSemaphore(2)


async def initialize_fonts(db: AsyncSession, settings: Settings) -> None:
    """登记预置字体，允许内容一致的预置文件接替缺失的上传副本。"""
    repo = FontRepository(db)
    store = FontStore(settings)
    registered = restored = 0
    async with db.begin():
        # 已登记的预置文件仍以原摘要为准，上传来源的同名项可能需要恢复。
        known = {scope.font_name for scope, font in await repo.entries() if font.source == "local"}
        try:
            discovered = await to_thread.run_sync(store.discover, known)
        except OSError:
            logger.warning("无法读取预置字体目录")
            return
        if discovered:
            # 先在锁外完成文件扫描，再串行复核同名绑定和物理记录，避免多进程重复登记。
            await repo.lock_catalog()
            bound = {scope.font_name: font.sha256 for scope, font in await repo.entries()}
            for item in discovered:
                name, digest = item["file_name"], item["sha256"]
                if name in bound and bound[name] != digest:
                    continue
                font = await repo.by_digest(digest)
                if font is None:
                    font = CadFont(**item)
                    db.add(font)
                    await db.flush()
                elif await to_thread.run_sync(store.missing_upload, font):
                    # 仅更改共享文件定位，不替换摘要、归属编号、授权或全局停用状态。
                    if (
                        font.size_bytes != item["size_bytes"]
                        or font.font_type != item["font_type"]
                        or await repo.storage_key_used(item["storage_key"])
                    ):
                        logger.warning("预置字体与旧记录冲突，跳过恢复 font_id=%s", font.id)
                        continue
                    font.source = "local"
                    font.storage_key = item["storage_key"]
                    restored += 1
                if name not in bound:
                    await repo.attach(font, name, None, False)
                    registered += 1
    logger.info("字体目录同步完成 discovered=%s registered=%s restored=%s", len(discovered), registered, restored)


class FontService:
    """系统、项目、个人分别校验管理员身份、项目权限和当前账号。"""

    def __init__(self, db: AsyncSession, actor: Profile, settings: Settings, *, personal: bool = False, project_id: UUID | None = None):
        """目录由服务端路由选择，绝不接受请求传入的目标用户编号。"""
        if personal and project_id is not None:
            raise InvalidMaterial("FONT_ACCESS", "Ambiguous font library.")
        self.project_id = project_id
        self.system = project_id is None and not personal
        if self.system and not actor.is_admin:
            raise Forbidden("ADMIN_REQUIRED", "Administrator access is required.")
        self.actor = actor
        self.owner = actor.id if personal else None
        self.db = db
        self.repo = FontRepository(db)
        self.store = FontStore(settings)
        self.reader = DwgReader(settings)
        self.quota = (settings.cad_project_font_mb if project_id else settings.cad_personal_font_mb) * 1024 * 1024

    async def _project_access(self, *, write: bool, lock: bool = True) -> None:
        """项目只读成员可查看字体，已完成项目禁止变更，耗时试绘结束后再次复核。"""
        if self.project_id is None:
            return
        project, _ = await ProjectService(self.db, self.actor.id).require_access(self.project_id, write=write, lock=lock)
        if write:
            WorkspaceService.ensure_open(project)

    async def project_fonts(self) -> ProjectFonts:
        """列出当前项目的绑定并按项目累计配额，避免暴露成员个人目录。"""
        await self._project_access(write=False)
        items = [self._info(scope, font) for scope, font in await self.repo.entries(project_id=self.project_id)]
        return ProjectFonts(items=items, used_bytes=sum(i.size_bytes for i in items), quota_bytes=self.quota)

    async def _authorize(self) -> None:
        """在提交前锁定并复核账号状态和管理权限。"""
        await self._project_access(write=True)
        actor = await UserRepository(self.db).lock_user(self.actor.id, read=True)
        if not actor or not actor.is_active or (self.system and not actor.is_admin):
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
        return PersonalFonts(items=items, used_bytes=sum(i.size_bytes for i in items if i.scope_type == "USER"), quota_bytes=self.quota)

    def _discard(self, path) -> None:
        """只清理服务端生成的上传副本，清理失败不覆盖已提交的结果。"""
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("清理字体副本失败 actor_id=%s", self.actor.id)

    async def upload(self, name: str, stream: BinaryIO, confirmed: bool) -> FontInfo:
        """先试绘再进入去重事务，相同内容只增加当前目录归属，不复用他人的授权。"""
        if self.project_id:
            await self._project_access(write=True, lock=False)
            # 外部试绘不占用项目锁或数据库连接，写入前必须重新鉴权。
            await self.db.rollback()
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
            current = await self.repo.entries(self.owner, project_id=self.project_id)
            if any(scope.font_name == name or row.sha256 == candidate.sha256 for scope, row in current):
                raise Conflict("FONT_EXISTS", "Font already registered in this library.")
            if not self.system and sum(row.size_bytes for _, row in current) + candidate.size_bytes > self.quota:
                if self.project_id:
                    raise UploadTooLarge("PROJECT_FONT_QUOTA", "Project font quota exceeded.")
                raise UploadTooLarge("FONT_QUOTA", "Personal font quota exceeded.")
            existing = await self.repo.by_digest(candidate.sha256)
            if existing and not existing.is_enabled:
                raise Forbidden("FONT_BLOCKED", "Font has been disabled globally.")
            if existing is None:
                self.db.add(candidate)
                await self.db.flush()
            font = existing or candidate
            scope = await self.repo.attach(font, name, self.owner, True, self.project_id)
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
        pair = await self.repo.lock(entry_id, self.owner, self.project_id)
        if pair is None:
            raise NotFound("FONT_NOT_FOUND", "Unknown font.")
        return pair

    async def update(self, font_id: UUID, data: FontUpdate) -> FontInfo:
        """项目和个人开关只影响本范围，不能绕过管理员对物理文件的全局停用。"""
        await self._authorize()
        scope, font = await self._locked(font_id)
        if data.is_enabled:
            if not self.system and not font.is_enabled:
                raise Forbidden("FONT_BLOCKED", "Font has been disabled globally.")
            if not (scope.license_confirmed or data.license_confirmed):
                raise InvalidMaterial("FONT_LICENSE", "Font usage confirmation is required.")
            await to_thread.run_sync(self.reader.check_font, self.store.path(font), font.sha256)
            scope.license_confirmed = True
        scope.is_enabled = data.is_enabled
        if self.system:
            font.is_enabled = data.is_enabled
        result = self._info(scope, font)
        await self.db.commit()
        logger.info("更新字体状态 actor_id=%s scope_id=%s enabled=%s", self.actor.id, font_id, result.is_enabled)
        return result

    async def remove(self, font_id: UUID) -> None:
        """只移除当前个人或项目绑定，最后一处引用提交删除后再回收上传副本。"""
        if self.system:
            raise Forbidden("FONT_ACCESS", "Personal or project library required.")
        # 与上传保持项目、账号、目录、文件的加锁顺序，防止并发上传与最后一次移除互等。
        await self._authorize()
        await self.repo.lock_catalog()
        scope, font = await self._locked(font_id)
        path = self.store.path(font)
        discard = await self.repo.detach(scope, font)
        await self.db.commit()
        if discard:
            self._discard(path)
        logger.info("移除字体归属 actor_id=%s scope_id=%s", self.actor.id, font_id)

    async def batch(self, data: FontBatchRequest) -> FontBatchResult:
        """按顺序批量处理多选字体的授权确认、启用、停用或移除，单项失败不影响其余项。"""
        if data.action == "delete" and self.system:
            raise Forbidden("FONT_ACCESS", "System fonts cannot be deleted.")
        if data.action == "confirm_license" and not data.license_confirmed:
            raise InvalidMaterial("FONT_LICENSE", "Font usage confirmation is required.")

        error_messages = {
            "FONT_NOT_FOUND": "未找到该字体",
            "FONT_BLOCKED": "该字体已被管理员全局停用",
            "FONT_LICENSE": "请先确认有权使用该字体",
            "FONT_INVALID": "字体文件损坏或字形数据无效",
            "FONT_STORAGE": "字体文件不可用或内容已改变",
            "FONT_ACCESS": "当前账号无权执行字体操作",
            "PROJECT_COMPLETED": "项目已完成，请先重新打开项目再编辑",
            "PROJECT_READ_ONLY": "你只有该项目的查看权限",
        }
        unique_ids = list(dict.fromkeys(data.font_ids))
        succeeded: list[FontInfo] = []
        deleted_ids: list[UUID] = []
        failed: list[FontBatchFailure] = []

        for font_id in unique_ids:
            file_name: str | None = None
            try:
                if data.action == "delete":
                    await self._authorize()
                    await self.repo.lock_catalog()
                    scope, font = await self._locked(font_id)
                    file_name = scope.font_name
                    path = self.store.path(font)
                    discard = await self.repo.detach(scope, font)
                    await self.db.commit()
                    if discard:
                        self._discard(path)
                    deleted_ids.append(font_id)
                    continue

                await self._authorize()
                scope, font = await self._locked(font_id)
                file_name = scope.font_name
                if data.action == "confirm_license":
                    # 确认授权前必须试绘校验物理文件完整性，勾选“同时启用”时同步开启。
                    if data.also_enable and not self.system and not font.is_enabled:
                        raise Forbidden("FONT_BLOCKED", "Font has been disabled globally.")
                    await to_thread.run_sync(self.reader.check_font, self.store.path(font), font.sha256)
                    scope.license_confirmed = True
                    if data.also_enable:
                        scope.is_enabled = True
                        if self.system:
                            font.is_enabled = True
                elif data.action == "enable":
                    if not self.system and not font.is_enabled:
                        raise Forbidden("FONT_BLOCKED", "Font has been disabled globally.")
                    if not (scope.license_confirmed or data.license_confirmed):
                        raise InvalidMaterial("FONT_LICENSE", "Font usage confirmation is required.")
                    await to_thread.run_sync(self.reader.check_font, self.store.path(font), font.sha256)
                    scope.license_confirmed = True
                    scope.is_enabled = True
                    if self.system:
                        font.is_enabled = True
                else:
                    scope.is_enabled = False
                    if self.system:
                        font.is_enabled = False
                info = self._info(scope, font)
                await self.db.commit()
                succeeded.append(info)
            except ServiceError as exc:
                await self.db.rollback()
                failed.append(
                    FontBatchFailure(
                        id=font_id,
                        file_name=file_name,
                        code=exc.code,
                        message=error_messages.get(exc.code, "该字体处理失败"),
                    )
                )

        logger.info(
            "批量处理字体完成 actor_id=%s action=%s succeeded=%s deleted=%s failed=%s",
            self.actor.id,
            data.action,
            len(succeeded),
            len(deleted_ids),
            len(failed),
        )
        return FontBatchResult(succeeded=succeeded, deleted_ids=deleted_ids, failed=failed)
