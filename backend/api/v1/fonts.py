"""系统、个人与项目字体库的查询、登记、启停与个人移除接口。"""

from http import HTTPStatus
from typing import Annotated

from agile.web import R
from fastapi import APIRouter, Depends, Form, UploadFile
from pydantic import UUID7

from backend.api.v1.auth import CurrentUser
from backend.core.config import Settings, get_settings
from backend.schemas.fonts import (
    FontBatchRequest,
    FontBatchResult,
    FontInfo,
    FontUpdate,
    PersonalFonts,
    ProjectFonts,
)
from backend.schemas.rbac import Directory
from backend.services.errors import UploadTooLarge
from backend.services.font_service import FontService
from backend.storage.database import Database
from backend.storage.fonts import MAX_BYTES

router = APIRouter(prefix="/cad-fonts", tags=["cad-fonts"])
personal_router = APIRouter(prefix="/me/cad-fonts", tags=["cad-fonts"])


project_router = APIRouter(prefix="/projects/{project_id}/cad-fonts", tags=["cad-fonts"])


def font_service(db: Database, user: CurrentUser, settings: Annotated[Settings, Depends(get_settings)]) -> FontService:
    """仅向具备管理身份的请求提供系统字体服务。"""
    return FontService(db, user, settings)


def personal_service(db: Database, user: CurrentUser, settings: Annotated[Settings, Depends(get_settings)]) -> FontService:
    """从当前会话确定个人字体所有者。"""
    return FontService(db, user, settings, personal=True)


Fonts = Annotated[FontService, Depends(font_service)]
Personal = Annotated[FontService, Depends(personal_service)]


@router.get("")
async def list_fonts(service: Fonts) -> R[Directory[FontInfo]]:
    """列出系统共享字体及使用确认状态。"""
    return R[Directory[FontInfo]].success(data=Directory[FontInfo](await service.list_fonts()))


@router.post("", status_code=201)
async def upload_font(service: Fonts, file: UploadFile, license_confirmed: Annotated[bool, Form()] = False) -> R[FontInfo]:
    """登记单个字体，批量上传时每个文件独立报告处理结果。"""
    if file.size is not None and file.size > MAX_BYTES:
        raise UploadTooLarge("FONT_TOO_LARGE", "Font exceeds the size limit.")
    result = await service.upload(file.filename or "", file.file, license_confirmed)
    return R[FontInfo].success(code=201, http_status=HTTPStatus.CREATED, data=result)


@router.put("/{font_id}")
async def update_font(font_id: UUID7, data: FontUpdate, service: Fonts) -> R[FontInfo]:
    """更新指定字体的启用状态。"""
    return R[FontInfo].success(data=await service.update(font_id, data))


@router.post("/batch")
async def batch_fonts(data: FontBatchRequest, service: Fonts) -> R[FontBatchResult]:
    """批量确认系统字体授权、启用或停用，单项失败不影响其余项。"""
    return R[FontBatchResult].success(data=await service.batch(data))


@personal_router.get("")
async def my_fonts(service: Personal) -> R[PersonalFonts]:
    """返回个人字体、只读系统目录和本人的容量信息。"""
    return R[PersonalFonts].success(data=await service.personal_fonts())


@personal_router.post("", status_code=201)
async def add_my_font(service: Personal, file: UploadFile, license_confirmed: Annotated[bool, Form()] = False) -> R[FontInfo]:
    """将校验通过的字体登记到个人目录。"""
    return await upload_font(service, file, license_confirmed)


@personal_router.put("/{font_id}")
async def toggle_my_font(font_id: UUID7, data: FontUpdate, service: Personal) -> R[FontInfo]:
    """启用或停用本人拥有的字体。"""
    return R[FontInfo].success(data=await service.update(font_id, data))


@personal_router.delete("/{font_id}")
async def remove_my_font(font_id: UUID7, service: Personal) -> R[None]:
    """删除当前用户的字体归属，不影响他人的绑定。"""
    await service.remove(font_id)
    return R[None].success()


@personal_router.post("/batch")
async def batch_my_fonts(data: FontBatchRequest, service: Personal) -> R[FontBatchResult]:
    """批量启用、停用或移除本人拥有的字体。"""
    return R[FontBatchResult].success(data=await service.batch(data))


def project_service(project_id: UUID7, db: Database, user: CurrentUser, settings: Annotated[Settings, Depends(get_settings)]) -> FontService:
    """由项目路径确定共享目录，业务层校验成员权限。"""
    return FontService(db, user, settings, project_id=project_id)


ProjectLibrary = Annotated[FontService, Depends(project_service)]


@project_router.get("")
async def project_fonts(service: ProjectLibrary) -> R[ProjectFonts]:
    """返回成员可见的项目字体及用量。"""
    return R[ProjectFonts].success(data=await service.project_fonts())


@project_router.post("", status_code=201)
async def add_project_font(service: ProjectLibrary, file: UploadFile, license_confirmed: Annotated[bool, Form()] = False) -> R[FontInfo]:
    """登记已确认项目共享授权的字体。"""
    return await upload_font(service, file, license_confirmed)


@project_router.put("/{font_id}")
async def toggle_project_font(font_id: UUID7, data: FontUpdate, service: ProjectLibrary) -> R[FontInfo]:
    """只切换当前项目的字体绑定。"""
    return R[FontInfo].success(data=await service.update(font_id, data))


@project_router.delete("/{font_id}")
async def remove_project_font(font_id: UUID7, service: ProjectLibrary) -> R[None]:
    """移除项目绑定，保留其他归属。"""
    await service.remove(font_id)
    return R[None].success()


@project_router.post("/batch")
async def batch_project_fonts(data: FontBatchRequest, service: ProjectLibrary) -> R[FontBatchResult]:
    """批量启用、停用或移除当前项目的共享字体。"""
    return R[FontBatchResult].success(data=await service.batch(data))
