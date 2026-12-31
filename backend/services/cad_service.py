import hashlib
import json
from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID

from anyio import to_thread

from backend.adapters.cad.reader import DwgReader, converter
from backend.repositories.font_repository import FontRepository
from backend.schemas.cad import CadPreview
from backend.services.errors import Conflict, InvalidMaterial, StorageUnavailable
from backend.services.preview_cache import PreviewCache
from backend.services.workspace_service import WorkspaceService
from backend.storage.fonts import FontStore
from backend.storage.preview_cache import CachedPreview

_slots = BoundedSemaphore(2)
# 改动解析、排版或渲染语义时同步升级，禁止跨版本复用旧结果。
PREVIEW_VERSION = 5


def font_revision(fonts: dict) -> str:
    """有效目录按匹配顺序取摘要，前端只收到版本号，不暴露路径或其他目录内容。"""
    catalog = [(name, item[1:] if item else None) for name, item in fonts.items()]
    return hashlib.sha256(json.dumps(catalog).encode()).hexdigest()


def signature(path: Path) -> tuple:
    """识别部署文件替换和缺失，避免已停用或损坏的字体仍出现在旧预览中。"""
    try:
        stat = path.stat()
        return str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
    except OSError:
        return str(path), None


def preview_key(reader: DwgReader, path: Path, digest: str, identity: tuple, fonts: dict) -> str:
    """核对实际原件摘要并绑定查看者、字体快照、转换器与解析预算。"""
    try:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise Conflict("CAD_CHANGED", "Source checksum mismatch.")
    except OSError as exc:
        raise StorageUnavailable("CAD_UNAVAILABLE", "Drawing is unavailable.") from exc
    settings = reader.settings
    binary = converter(settings)
    # 字体顺序也决定了省略扩展名时的匹配优先级。
    manifest = [(name, (signature(Path(item[0])), *item[1:]) if item else None) for name, item in fonts.items()]
    limits = (settings.cad_max_entities, settings.cad_max_points, settings.cad_preview_mb, settings.cad_timeout_seconds, settings.cad_memory_mb)
    inputs = (PREVIEW_VERSION, identity, digest, signature(binary), limits, manifest)
    return hashlib.sha256(json.dumps(inputs, default=str).encode()).hexdigest()


class CadService:
    """校验项目原件归属，限制每个服务进程并发转换的图纸数量。"""

    def __init__(self, workspace: WorkspaceService, reader: DwgReader, cache: PreviewCache):
        """复用工作台访问控制和只读的图纸解析器。"""
        self.workspace = workspace
        self.reader = reader
        self.cache = cache

    async def _fonts(self, project_id: UUID, system_fonts_only: bool) -> dict:
        """调用方先鉴权，系统模式同时排除项目与个人绑定。"""
        repo = FontRepository(self.workspace.db)
        rows = (
            await repo.entries()
            if system_fonts_only
            else await repo.entries(self.workspace.projects.user_id, project_id=project_id, include_system=True)
        )
        return FontStore(self.reader.settings).sources(rows)

    async def revision(self, project_id: UUID, system_fonts_only: bool) -> str:
        """轻量复核当前用户与项目的字体版本，不触发 DWG 解析。"""
        await self.workspace.projects.require_access(project_id)
        return font_revision(await self._fonts(project_id, system_fonts_only))

    async def preview(self, project_id: UUID, file_id: UUID, *, system_fonts_only: bool = False, refresh: bool = False) -> tuple[CachedPreview, str]:
        """鉴权后再检查文件格式，避免通过错误码泄露其他项目的资料。"""
        path, file = await self.workspace.resolve_file(project_id, file_id)
        if Path(file.original_name).suffix.lower() != ".dwg":
            raise InvalidMaterial("CAD_FORMAT", "Only DWG files can be previewed.")
        digest = file.sha256
        user_id = self.workspace.projects.user_id
        fonts = await self._fonts(project_id, system_fonts_only)
        # 后续只处理文件，不在耗时的转换期间占用数据库连接。
        await self.workspace.db.rollback()
        if not self.reader.settings.cad_cache_enabled:
            drawing = await self._convert(path, file_id, digest, fonts)
            return CachedPreview(drawing, "", 0, 0), "disabled"
        identity = (user_id, project_id, file_id, system_fonts_only)
        key = await to_thread.run_sync(preview_key, self.reader, path, digest, identity, fonts)
        return await self.cache.get(key, lambda: self._convert(path, file_id, digest, fonts), refresh)

    async def _convert(self, path: Path, file_id: UUID, digest: str, fonts: dict) -> CadPreview:
        """只有确实需要转换的请求才占用有限的子进程名额。"""
        if not _slots.acquire(blocking=False):
            raise StorageUnavailable("CAD_BUSY", "Drawing conversion capacity exhausted.")
        try:
            drawing = await to_thread.run_sync(self.reader.read, path, str(file_id), digest, fonts)
            return drawing.model_copy(update={"font_revision": font_revision(fonts)})
        finally:
            _slots.release()
