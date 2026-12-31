"""系统用户、角色、资源授权与资料审核接口。"""

from http import HTTPStatus
from typing import Annotated

from agile.web import R
from fastapi import APIRouter, Depends, UploadFile
from fastapi.responses import FileResponse
from pydantic import UUID7

from backend.api.responses import DATETIME_FORMAT
from backend.api.v1.auth import Auth, CurrentUser
from backend.core.config import Settings, get_settings
from backend.schemas.auth import Profile, ProfileChangeRequestInfo
from backend.schemas.rbac import (
    AdminUpdate,
    Directory,
    PasswordReset,
    ProfileReviewDecision,
    ResourceCreate,
    ResourceInfo,
    RoleCreate,
    RoleGrants,
    RoleInfo,
    UserCreate,
    UserGrants,
    UserProfileUpdate,
    UserSummary,
)
from backend.services.errors import UploadTooLarge
from backend.services.rbac_service import RbacService
from backend.storage.database import Database

router = APIRouter(tags=["rbac"])


def rbac_service(
    db: Database, user: CurrentUser, settings: Annotated[Settings, Depends(get_settings)]
) -> RbacService:
    """使用请求会话、配置和已认证的用户身份创建授权服务。"""
    return RbacService(db, user, settings)


Rbac = Annotated[RbacService, Depends(rbac_service)]


@router.get("/users")
async def list_users(service: Rbac) -> R[Directory[UserSummary]]:
    """列出用户资料、头像标识、管理身份、关联角色和待审状态。"""
    return R[Directory[UserSummary]].success(data=Directory[UserSummary](await service.list_users()))


@router.post("/users", status_code=201)
async def create_user(data: UserCreate, service: Rbac) -> R[Profile]:
    """创建无管理权限和业务授权的普通账号，可附带可选姓名和手机号。"""
    return R[Profile].success(code=201, http_status=HTTPStatus.CREATED, data=await service.create_user(data))


@router.put("/users/{user_id}/profile")
async def update_user_profile(user_id: UUID7, data: UserProfileUpdate, service: Rbac) -> R[Profile]:
    """管理员直接编辑目标用户的真实姓名与手机号。"""
    return R[Profile].success(data=await service.update_user_profile(user_id, data))


@router.put("/users/{user_id}/avatar")
async def upload_user_avatar(user_id: UUID7, file: UploadFile, service: Rbac) -> R[Profile]:
    """管理员为目标用户上传或替换头像。"""
    max_bytes = service.settings.avatar_max_mb * 1024 * 1024
    if file.size is not None and file.size > max_bytes:
        raise UploadTooLarge("AVATAR_TOO_LARGE", "Avatar exceeds the size limit.")
    return R[Profile].success(data=await service.update_user_avatar(user_id, file.filename or "", file.file))


@router.delete("/users/{user_id}/avatar")
async def delete_user_avatar(user_id: UUID7, service: Rbac) -> R[Profile]:
    """管理员清除目标用户的自定义头像。"""
    return R[Profile].success(data=await service.delete_user_avatar(user_id))


@router.get("/users/{user_id}/avatar")
async def get_user_avatar(user_id: UUID7, _: CurrentUser, auth: Auth) -> FileResponse:
    """经登录鉴权读取指定用户的头像文件，禁止浏览器嗅探内容类型。"""
    path, media_type = await auth.read_avatar(user_id)
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


@router.get("/users/{user_id}/profile-history")
async def list_user_profile_history(user_id: UUID7, service: Rbac) -> R[Directory[ProfileChangeRequestInfo]]:
    """按用户维度查询姓名与手机号的历史变更记录与待审核申请。"""
    return R[Directory[ProfileChangeRequestInfo]].success(
        data=Directory[ProfileChangeRequestInfo](await service.list_user_profile_history(user_id)),
        datetime_format=DATETIME_FORMAT,
    )


@router.get("/profile-requests")
async def list_profile_requests(service: Rbac) -> R[Directory[ProfileChangeRequestInfo]]:
    """列出全部用户姓名与手机号修改审核申请，待审核排在最前。"""
    return R[Directory[ProfileChangeRequestInfo]].success(
        data=Directory[ProfileChangeRequestInfo](await service.list_profile_requests()),
        datetime_format=DATETIME_FORMAT,
    )


@router.put("/profile-requests/{request_id}/review")
async def review_profile_request(
    request_id: UUID7, data: ProfileReviewDecision, service: Rbac
) -> R[ProfileChangeRequestInfo]:
    """管理员审核通过或驳回用户的姓名与手机号修改申请。"""
    return R[ProfileChangeRequestInfo].success(
        data=await service.review_profile_request(request_id, data),
        datetime_format=DATETIME_FORMAT,
    )


@router.put("/users/{user_id}/admin")
async def set_admin(user_id: UUID7, data: AdminUpdate, service: Rbac) -> R[Profile]:
    """由 root 设置其他账号的管理员身份。"""
    return R[Profile].success(data=await service.set_admin(user_id, data.is_admin))


@router.put("/users/{user_id}/password")
async def reset_password(user_id: UUID7, data: PasswordReset, service: Rbac) -> R[None]:
    """管理员重置其他用户的密码并注销其全部会话。"""
    await service.reset_password(user_id, data)
    return R[None].success()


@router.get("/users/{user_id}/grants")
async def get_user_grants(user_id: UUID7, service: Rbac) -> R[UserGrants]:
    """查询用户角色和直接授权。"""
    return R[UserGrants].success(data=await service.get_user_grants(user_id))


@router.put("/users/{user_id}/grants")
async def set_user_grants(user_id: UUID7, data: UserGrants, service: Rbac) -> R[None]:
    """替换用户的全部角色及直接资源。"""
    await service.set_user_grants(user_id, data)
    return R[None].success()


@router.get("/roles")
async def list_roles(service: Rbac) -> R[Directory[RoleInfo]]:
    """返回角色与资源关联清单。"""
    return R[Directory[RoleInfo]].success(data=Directory[RoleInfo](await service.list_roles()))


@router.post("/roles", status_code=201)
async def create_role(data: RoleCreate, service: Rbac) -> R[RoleInfo]:
    """创建角色并授予初始资源。"""
    return R[RoleInfo].success(code=201, http_status=HTTPStatus.CREATED, data=await service.create_role(data))


@router.put("/roles/{role_id}/resources")
async def set_role_resources(role_id: UUID7, data: RoleGrants, service: Rbac) -> R[None]:
    """替换角色的全部授权资源。"""
    await service.set_role_resources(role_id, data)
    return R[None].success()


@router.get("/resources")
async def list_resources(service: Rbac) -> R[Directory[ResourceInfo]]:
    """返回可供分配的完整资源目录。"""
    return R[Directory[ResourceInfo]].success(data=Directory[ResourceInfo](await service.list_resources()))


@router.post("/resources", status_code=201)
async def create_resource(data: ResourceCreate, service: Rbac) -> R[ResourceInfo]:
    """登记菜单或按钮资源。"""
    return R[ResourceInfo].success(code=201, http_status=HTTPStatus.CREATED, data=await service.create_resource(data))
