"""系统用户、角色和资源授权接口。"""

from http import HTTPStatus
from typing import Annotated

from agile.web import R
from fastapi import APIRouter, Depends
from pydantic import UUID7

from backend.api.v1.auth import CurrentUser
from backend.schemas.auth import Profile
from backend.schemas.rbac import (
    AdminUpdate,
    Directory,
    PasswordReset,
    ResourceCreate,
    ResourceInfo,
    RoleCreate,
    RoleGrants,
    RoleInfo,
    UserCreate,
    UserGrants,
)
from backend.services.rbac_service import RbacService
from backend.storage.database import Database

router = APIRouter(tags=["rbac"])


def rbac_service(db: Database, user: CurrentUser) -> RbacService:
    """使用请求会话和已认证的用户身份创建授权服务。"""
    return RbacService(db, user)


Rbac = Annotated[RbacService, Depends(rbac_service)]


@router.get("/users")
async def list_users(service: Rbac) -> R[Directory[Profile]]:
    """列出用户编号、用户名和管理员身份。"""
    return R[Directory[Profile]].success(data=Directory[Profile](await service.list_users()))


@router.post("/users", status_code=201)
async def create_user(data: UserCreate, service: Rbac) -> R[Profile]:
    """创建无管理权限和业务授权的普通账号。"""
    return R[Profile].success(code=201, http_status=HTTPStatus.CREATED, data=await service.create_user(data))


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
