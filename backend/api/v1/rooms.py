from typing import Annotated

from agile.utils import LogHelper
from agile.web import R
from fastapi import APIRouter, Depends, Query, Request
from pydantic import UUID7

from backend.adapters.cad.reader import DwgReader
from backend.api.v1.workspace import Workspace, preview_cache
from backend.core.config import Settings, get_settings
from backend.domain.room import RoomPoint, RoomResult, RoomScope
from backend.domain.room_batch import BatchRequest, BatchResult
from backend.domain.room_plans import PlanRegion, PlanRequest, PlanResult
from backend.schemas.room import GroupEdit, GroupInput, GroupView, PlanReviewInput, RoomCatalog, RoomChange, RoomConfirm, RoomDetail
from backend.schemas.room_vision import VisionRequest, VisionReview
from backend.services.cad_service import CadService
from backend.services.preview_cache import PreviewCache
from backend.services.room_service import RoomService
from backend.services.room_vision import VisionReviews

router = APIRouter(prefix="/projects/{project_id}/files/{file_id}", tags=["rooms"])
logger = LogHelper.get_logger(title="[ROOMS]")


def room_service(
    workspace: Workspace, settings: Annotated[Settings, Depends(get_settings)], cache: Annotated[PreviewCache, Depends(preview_cache)]
) -> RoomService:
    """注入经过项目授权的工作台和应用级预览缓存。"""
    return RoomService(CadService(workspace, DwgReader(settings), cache))


Rooms = Annotated[RoomService, Depends(room_service)]


async def vision_reviews(request: Request) -> VisionReviews:
    """在同一事件循环中按需初始化，避免首批并发请求创建多个缓存实例。"""
    if not hasattr(request.app.state, "vision_reviews"):
        request.app.state.vision_reviews = VisionReviews()
    return request.app.state.vision_reviews


@router.post("/rooms/review-vision")
async def review_vision(
    project_id: UUID7, file_id: UUID7, request: VisionRequest, rooms: Rooms, reviews: Annotated[VisionReviews, Depends(vision_reviews)]
) -> R[VisionReview]:
    """按需复核一个内环，失败时返回可继续人工处理的状态。"""
    result = await rooms.review_vision(project_id, file_id, request, reviews)
    logger.info("房间视觉复核 project_id=%s file_id=%s status=%s cache=%s", project_id, file_id, result.status, result.cache)
    return R[VisionReview].success(data=result)


@router.get("/rooms")
async def list_rooms(project_id: UUID7, file_id: UUID7, rooms: Rooms) -> R[RoomCatalog]:
    """列出主图的分组和已确认房间轮廓。"""
    return R[RoomCatalog].success(data=await rooms.catalog(project_id, file_id))


@router.get("/rooms/{room_id}")
async def get_room(project_id: UUID7, file_id: UUID7, room_id: UUID7, rooms: Rooms) -> R[RoomDetail]:
    """读取指定房间编辑所需的完整证据。"""
    return R[RoomDetail].success(data=await rooms.read(project_id, file_id, room_id))


@router.post("/rooms/recognize")
async def recognize_room(project_id: UUID7, file_id: UUID7, scope: RoomScope, rooms: Rooms) -> R[RoomResult]:
    """每次按选区识别一个候选，不改变任何已保存房间。"""
    result = await rooms.recognize(project_id, file_id, scope)
    logger.info("房间识别完成 project_id=%s file_id=%s walls=%s openings=%s", project_id, file_id, len(result.walls), len(result.shape.openings))
    return R[RoomResult].success(data=result)


@router.post("/rooms/detect-plans")
async def detect_plans(project_id: UUID7, file_id: UUID7, request: PlanRequest, rooms: Rooms) -> R[PlanResult]:
    """识别主图中的独立平面范围，保留位置相异的同名平面。"""
    result = await rooms.plans(project_id, file_id, request)
    logger.info("平面分区完成 project_id=%s file_id=%s regions=%s limited=%s", project_id, file_id, len(result.regions), result.limited)
    return R[PlanResult].success(data=result)


@router.put("/rooms/plan-review")
async def review_plan(project_id: UUID7, file_id: UUID7, request: PlanReviewInput, rooms: Rooms) -> R[PlanRegion]:
    """确认、修正或撤回指定分区的图名，不改写原图文字。"""
    plan = await rooms.review_plan(project_id, file_id, request)
    logger.info("平面图名复核 project_id=%s file_id=%s region=%s version=%s", project_id, file_id, plan.key, plan.version)
    return R[PlanRegion].success(data=plan)


@router.post("/rooms/recognize-batch")
async def recognize_batch(project_id: UUID7, file_id: UUID7, request: BatchRequest, rooms: Rooms) -> R[BatchResult]:
    """只读扫描指定选区或整图，按楼层和方案返回候选与待复核区域。"""
    result = await rooms.recognize_batch(project_id, file_id, request)
    logger.info(
        "批量识别完成 project_id=%s file_id=%s items=%s skipped=%s truncated=%s",
        project_id,
        file_id,
        len(result.items),
        result.existing_count,
        result.truncated,
    )
    return R[BatchResult].success(data=result)


@router.post("/rooms/recognize-point")
async def recognize_point(project_id: UUID7, file_id: UUID7, request: RoomPoint, rooms: Rooms) -> R[RoomResult]:
    """按源图室内点逐级检索，返回候选或待核对原因，不创建房间。"""
    result = await rooms.recognize(project_id, file_id, request)
    logger.info("房间点选完成 project_id=%s file_id=%s vertices=%s notices=%s", project_id, file_id, len(result.shape.boundary), result.notices)
    return R[RoomResult].success(data=result)


@router.post("/rooms")
async def create_room(project_id: UUID7, file_id: UUID7, request: RoomConfirm, rooms: Rooms) -> R[RoomChange]:
    """新增房间，检测到重叠时等待客户端确认。"""
    change = await rooms.confirm(project_id, file_id, request)
    if change.saved:
        logger.info("新增房间 project_id=%s file_id=%s room_id=%s", project_id, file_id, change.saved.id)
    return R[RoomChange].success(data=change)


@router.put("/rooms/{room_id}")
async def update_room(project_id: UUID7, file_id: UUID7, room_id: UUID7, request: RoomConfirm, rooms: Rooms) -> R[RoomChange]:
    """仅更新目标房间，并检查房间与目标分组版本。"""
    change = await rooms.confirm(project_id, file_id, request, room_id)
    if change.saved:
        logger.info("更新房间 project_id=%s room_id=%s version=%s", project_id, room_id, change.saved.version)
    return R[RoomChange].success(data=change)


Version = Annotated[int, Query(ge=1, description="删除目标的当前版本")]


@router.delete("/rooms/{room_id}")
async def delete_room(project_id: UUID7, file_id: UUID7, room_id: UUID7, expected_version: Version, rooms: Rooms) -> R[bool]:
    """删除单个房间，不修改主图和其他房间。"""
    await rooms.delete_room(project_id, file_id, room_id, expected_version)
    logger.info("删除房间 project_id=%s file_id=%s room_id=%s", project_id, file_id, room_id)
    return R[bool].success(data=True)


@router.post("/room-scopes")
async def create_group(project_id: UUID7, file_id: UUID7, request: GroupInput, rooms: Rooms) -> R[GroupView]:
    """创建楼层、区域和方案分组。"""
    group = await rooms.save_group(project_id, file_id, request)
    logger.info("新增房间分组 project_id=%s group_id=%s", project_id, group.id)
    return R[GroupView].success(data=group)


@router.put("/room-scopes/{group_id}")
async def update_group(project_id: UUID7, file_id: UUID7, group_id: UUID7, request: GroupEdit, rooms: Rooms) -> R[GroupView]:
    """更新分组名称，同组房间随分组一起展示。"""
    group = await rooms.save_group(project_id, file_id, request, group_id)
    logger.info("更新房间分组 project_id=%s group_id=%s version=%s", project_id, group.id, group.version)
    return R[GroupView].success(data=group)


@router.delete("/room-scopes/{group_id}")
async def delete_group(project_id: UUID7, file_id: UUID7, group_id: UUID7, expected_version: Version, rooms: Rooms) -> R[bool]:
    """删除当前主图下没有关联房间的分组。"""
    await rooms.delete_group(project_id, file_id, group_id, expected_version)
    logger.info("删除房间分组 project_id=%s group_id=%s", project_id, group_id)
    return R[bool].success(data=True)
