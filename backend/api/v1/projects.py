from http import HTTPStatus
from typing import Annotated

from agile.utils import LogHelper
from agile.web import R
from fastapi import APIRouter, Depends, Query
from pydantic import UUID7

from backend.api.responses import DATETIME_FORMAT
from backend.api.v1.auth import CurrentUser
from backend.schemas.project import (
    Page,
    Pagination,
    ProjectCreate,
    ProjectDetail,
    ProjectEventView,
    ProjectQuery,
    ProjectSummary,
    ProjectUpdate,
)
from backend.services.project_service import ProjectService
from backend.storage.database import Database

logger = LogHelper.get_logger(title="[PROJECTS]")
router = APIRouter(prefix="/projects", tags=["projects"])


def project_service(user: CurrentUser, db: Database) -> ProjectService:
    """使用已认证的用户身份和请求会话创建项目服务。"""
    return ProjectService(db, user.id)


Projects = Annotated[ProjectService, Depends(project_service)]


@router.post("", status_code=201)
async def create_project(data: ProjectCreate, service: Projects) -> R[ProjectDetail]:
    """为当前用户新建私有项目。"""
    project = await service.create(data)
    logger.info("项目创建成功 project_id=%s user_id=%s", project.id, service.user_id)
    return R[ProjectDetail].success(
        code=201,
        http_status=HTTPStatus.CREATED,
        data=project,
        datetime_format=DATETIME_FORMAT,
    )


@router.get("")
async def list_projects(query: Annotated[ProjectQuery, Query()], service: Projects) -> R[Page[ProjectSummary]]:
    """按名称和完成标记筛选当前用户可访问的项目，分页返回结果。"""
    return R[Page[ProjectSummary]].success(data=await service.list_projects(query), datetime_format=DATETIME_FORMAT)


@router.get("/{project_id}")
async def get_project(project_id: UUID7, service: Projects) -> R[ProjectDetail]:
    """查询项目详情、当前修订和待解决问题。"""
    return R[ProjectDetail].success(data=await service.detail(project_id), datetime_format=DATETIME_FORMAT)


@router.patch("/{project_id}")
async def update_project(project_id: UUID7, data: ProjectUpdate, service: Projects) -> R[ProjectDetail]:
    """根据预期版本修改项目名称或完成标记。"""
    project = await service.update(project_id, data)
    if project.version != data.expected_version:
        logger.info(
            "项目更新成功 project_id=%s user_id=%s version=%s",
            project.id,
            service.user_id,
            project.version,
        )
    return R[ProjectDetail].success(data=project, datetime_format=DATETIME_FORMAT)


@router.get("/{project_id}/events")
async def list_project_events(
    project_id: UUID7,
    pagination: Annotated[Pagination, Query()],
    service: Projects,
) -> R[Page[ProjectEventView]]:
    """分页查询项目标记完成和重新打开的历史记录。"""
    return R[Page[ProjectEventView]].success(
        data=await service.events(project_id, pagination),
        datetime_format=DATETIME_FORMAT,
    )
