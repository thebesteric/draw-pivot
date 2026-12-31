from agile.web import R
from fastapi import APIRouter

from backend.api.responses import ERROR_RESPONSES

from . import auth, fonts, projects, rbac, rooms, workspace

router = APIRouter(prefix="/api/v1")
router.include_router(auth.router, responses=ERROR_RESPONSES)
router.include_router(rbac.router, responses=ERROR_RESPONSES)
router.include_router(fonts.router, responses=ERROR_RESPONSES)
router.include_router(fonts.personal_router, responses=ERROR_RESPONSES)
router.include_router(fonts.project_router, responses=ERROR_RESPONSES)
router.include_router(projects.router, responses=ERROR_RESPONSES)
router.include_router(workspace.router, responses=ERROR_RESPONSES)
router.include_router(rooms.router, responses=ERROR_RESPONSES)


@router.get("/health")
async def health() -> R[dict[str, str]]:
    """返回进程存活状态，不触发数据库访问。"""
    return R[dict[str, str]].success(data={"status": "ok"})
