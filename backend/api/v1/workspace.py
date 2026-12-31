from http import HTTPStatus
from typing import Annotated

from agile.utils import LogHelper
from agile.web import R
from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import UUID7

from backend.adapters.cad.reader import DwgReader
from backend.api.responses import DATETIME_FORMAT, ErrorDetail
from backend.api.v1.projects import Projects
from backend.core.config import ROOT, Settings, get_settings
from backend.schemas.cad import CadPreview
from backend.schemas.project import Page
from backend.schemas.workspace import (
    FileCategory,
    MessageCreate,
    MessageHistory,
    MessageView,
    ProjectFileQuery,
    ProjectFileView,
)
from backend.services.cad_service import CadService
from backend.services.errors import ServiceError, UploadTooLarge
from backend.services.preview_cache import PreviewCache
from backend.services.workspace_service import WorkspaceService
from backend.storage.files import LocalFileStore

router = APIRouter(prefix="/projects/{project_id}", tags=["workspace"])
logger = LogHelper.get_logger(title="[WORKSPACE]")


def workspace_service(projects: Projects, settings: Annotated[Settings, Depends(get_settings)]) -> WorkspaceService:
    """向工作台注入当前项目权限上下文和配置指定的原件存储。"""
    return WorkspaceService(projects, LocalFileStore(ROOT / settings.file_storage_root, settings.max_upload_mb * 1024**2))


Workspace = Annotated[WorkspaceService, Depends(workspace_service)]
Validator = Annotated[str | None, Header(alias="If-None-Match", description="当前登录会话已持有的附件或预览版本")]


def preview_cache(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> PreviewCache:
    """不同请求共用应用缓存，独立测试应用和配置覆盖使用各自的缓存实例。"""
    cache = getattr(request.app.state, "preview_cache", None)
    if cache is None or cache.settings is not settings:
        cache = request.app.state.preview_cache = PreviewCache(settings)
    return cache


@router.post("/files", status_code=201, responses={413: {"model": R[ErrorDetail]}})
async def upload_file(
    project_id: UUID7,
    service: Workspace,
    file: Annotated[UploadFile, File(description="项目原件")],
    category: Annotated[FileCategory, Form(description="主图、文档、效果图或补充资料")],
) -> R[ProjectFileView]:
    """追加一份项目原件，保留同名文件的每次上传记录。"""
    if file.size is not None and file.size > service.store.max_bytes:
        raise UploadTooLarge("FILE_TOO_LARGE", "Upload exceeds the configured limit.")
    result = await service.upload(project_id, file.filename or "", category, file.file)
    logger.info(
        "资料上传成功 project_id=%s file_id=%s user_id=%s bytes=%s",
        project_id,
        result.id,
        service.projects.user_id,
        result.size_bytes,
    )
    return R[ProjectFileView].success(code=201, http_status=HTTPStatus.CREATED, data=result, datetime_format=DATETIME_FORMAT)


@router.get("/files")
async def list_files(project_id: UUID7, service: Workspace, query: Annotated[ProjectFileQuery, Query()]) -> R[Page[ProjectFileView]]:
    """按类别筛选当前项目资料，以最近上传时间倒序分页。"""
    return R[Page[ProjectFileView]].success(data=await service.list_files(project_id, query), datetime_format=DATETIME_FORMAT)


@router.get(
    "/files/{file_id}",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}, 304: {"description": "原件未变化"}},
)
async def download_file(project_id: UUID7, file_id: UUID7, service: Workspace, if_none_match: Validator = None, refresh: bool = False) -> Response:
    """验证权限后以附件形式传输原始字节，禁止浏览器嗅探执行上传内容。"""
    path, name, etag = await service.download(project_id, file_id)
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "ETag": etag}
    if not refresh and if_none_match == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(
        path,
        filename=name,
        media_type="application/octet-stream",
        headers=headers,
    )


@router.get("/cad-fonts/revision")
async def font_revision(
    project_id: UUID7,
    service: Workspace,
    settings: Annotated[Settings, Depends(get_settings)],
    cache: Annotated[PreviewCache, Depends(preview_cache)],
    response: Response,
    system_fonts_only: bool = False,
) -> R[str]:
    """仅核对当前项目可用字体版本，供其他页面和设备的预览自动更新。"""
    response.headers["Cache-Control"] = "private, no-store"
    version = await CadService(service, DwgReader(settings), cache).revision(project_id, system_fonts_only)
    return R[str].success(data=version)


@router.get("/files/{file_id}/preview", response_model=R[CadPreview], responses={304: {"description": "预览未变化"}})
async def preview_dwg(
    project_id: UUID7,
    file_id: UUID7,
    service: Workspace,
    settings: Annotated[Settings, Depends(get_settings)],
    cache: Annotated[PreviewCache, Depends(preview_cache)],
    response: Response,
    system_fonts_only: bool = False,
    refresh: Annotated[bool, Query(description="强制重新读取当前 DWG 和生效字体，并更新缓存")] = False,
    if_none_match: Validator = None,
) -> R[CadPreview] | Response:
    """按项目权限返回 DWG 预检报告和 SVG 底图参数，不向客户端暴露文件路径。"""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        entry, origin = await CadService(service, DwgReader(settings), cache).preview(
            project_id, file_id, system_fonts_only=system_fonts_only, refresh=refresh
        )
    except ServiceError as exc:
        logger.warning("图纸预览失败 project_id=%s file_id=%s code=%s", project_id, file_id, exc.code)
        raise
    logger.info(
        "图纸预览完成 project_id=%s file_id=%s user_id=%s count=%s cache=%s memory_bytes=%s stats=%s",
        project_id,
        file_id,
        service.projects.user_id,
        len(entry.drawing.entities),
        origin,
        cache.memory.currsize,
        dict(cache.stats),
    )
    response.headers["X-Preview-Cache"] = origin
    if entry.etag:
        tag = f'W/"{entry.etag}"'
        response.headers["ETag"] = tag
        response.headers["X-Preview-Bytes"] = str(entry.size)
        # 只有重新鉴权、校验原件并核对字体版本后才允许浏览器复用。
        if not refresh and if_none_match == tag:
            return Response(status_code=304, headers=dict(response.headers))
    return R[CadPreview].success(data=entry.drawing)


@router.post("/messages")
async def send_message(project_id: UUID7, data: MessageCreate, service: Workspace) -> R[MessageView]:
    """保存文字和已有附件的引用，网络重试时返回原消息。"""
    message = await service.send(project_id, data)
    logger.info("留言已保存 project_id=%s message_id=%s user_id=%s", project_id, message.id, message.sender_id)
    return R[MessageView].success(data=message, datetime_format=DATETIME_FORMAT)


@router.get("/messages")
async def list_messages(
    project_id: UUID7,
    service: Workspace,
    before: Annotated[UUID7 | None, Query(description="只取该消息之前的历史记录")] = None,
    limit: Annotated[int, Query(ge=1, le=100, description="本次最多读取的消息数")] = 30,
    file_id: Annotated[UUID7 | None, Query(description="只显示引用该文件的消息")] = None,
) -> R[MessageHistory]:
    """读取项目对话历史，按时间正序展示当前批次。"""
    return R[MessageHistory].success(data=await service.history(project_id, before, limit, file_id), datetime_format=DATETIME_FORMAT)
