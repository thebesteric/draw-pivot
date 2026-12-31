from pathlib import Path
from threading import BoundedSemaphore
from uuid import UUID

from anyio import to_thread

from backend.adapters.cad.reader import DwgReader
from backend.repositories.font_repository import FontRepository
from backend.schemas.cad import CadPreview
from backend.services.errors import InvalidMaterial, StorageUnavailable
from backend.services.workspace_service import WorkspaceService
from backend.storage.fonts import FontStore

_slots = BoundedSemaphore(2)


class CadService:
    """校验项目原件归属，限制每个服务进程并发转换的图纸数量。"""

    def __init__(self, workspace: WorkspaceService, reader: DwgReader):
        """复用工作台访问控制和只读的图纸解析器。"""
        self.workspace = workspace
        self.reader = reader

    async def preview(self, project_id: UUID, file_id: UUID, *, system_fonts_only: bool = False) -> CadPreview:
        """鉴权后再检查文件格式，避免通过错误码泄露其他项目的资料。"""
        path, file = await self.workspace.resolve_file(project_id, file_id)
        if Path(file.original_name).suffix.lower() != ".dwg":
            raise InvalidMaterial("CAD_FORMAT", "Only DWG files can be previewed.")
        digest = file.sha256
        # 仅加载查看者本人和系统的字体，项目所有者的私人目录不会随图纸共享。
        owner = None if system_fonts_only else self.workspace.projects.user_id
        rows = await FontRepository(self.workspace.db).entries(owner, include_system=True)
        fonts = FontStore(self.reader.settings).sources(rows)
        # 后续只处理文件，不在耗时的转换期间占用数据库连接。
        await self.workspace.db.rollback()
        if not _slots.acquire(blocking=False):
            raise StorageUnavailable("CAD_BUSY", "Drawing conversion capacity exhausted.")
        try:
            return await to_thread.run_sync(self.reader.read, path, str(file_id), digest, fonts)
        finally:
            _slots.release()
