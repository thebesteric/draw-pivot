from typing import Annotated

from agile.utils import LogHelper
from agile.web import R
from fastapi import APIRouter, Depends, Response, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.api.responses import DATETIME_FORMAT
from backend.core.config import Settings, get_settings
from backend.schemas.auth import (
    Credentials,
    CurrentProfile,
    LoginResponse,
    PasswordChange,
    Profile,
    SelfProfileResult,
    SelfProfileUpdate,
    TokenResponse,
)
from backend.services.auth_service import AuthService
from backend.services.errors import Unauthorized, UploadTooLarge
from backend.storage.database import Database

logger = LogHelper.get_logger(title="[AUTH]")
router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False, description="填写令牌原文，Swagger 自动添加 Bearer 前缀。")


def bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    """只接受 Authorization 请求头中的单个 Bearer 凭据，缺失时统一返回 401。"""
    if not credentials or len(credentials.credentials.split()) != 1:
        raise Unauthorized("SESSION_REQUIRED", "A bearer token is required.")
    return credentials.credentials


BearerToken = Annotated[str, Depends(bearer_token)]


def auth_service(db: Database, settings: Annotated[Settings, Depends(get_settings)]) -> AuthService:
    """使用当前请求的数据库会话和签名配置创建认证服务。"""
    return AuthService(db, settings)


Auth = Annotated[AuthService, Depends(auth_service)]


async def current_user(auth: Auth, token: BearerToken) -> Profile:
    """仅用访问令牌认证业务请求，刷新凭据不能直接访问项目。"""
    return await auth.current_user(token)


CurrentUser = Annotated[Profile, Depends(current_user)]


@router.post("/login")
async def login(data: Credentials, response: Response, auth: Auth) -> R[LoginResponse]:
    """验证账号密码后返回用户资料和双令牌，禁止缓存包含凭据的响应。"""
    profile, tokens = await auth.login(data)
    response.headers["Cache-Control"] = "no-store"
    result = LoginResponse(user=profile, **TokenResponse.from_pair(tokens).model_dump())
    logger.info("登录成功 user_id=%s", profile.id)
    return R[LoginResponse].success(data=result, datetime_format=DATETIME_FORMAT)


@router.post("/refresh")
async def refresh(response: Response, auth: Auth, token: BearerToken) -> R[TokenResponse]:
    """使用请求头中的刷新令牌换取新双令牌，旧刷新令牌立即失效。"""
    tokens = await auth.refresh(token)
    response.headers["Cache-Control"] = "no-store"
    logger.info("已轮换登录凭据")
    return R[TokenResponse].success(data=TokenResponse.from_pair(tokens), datetime_format=DATETIME_FORMAT)


@router.get("/me")
async def me(user: CurrentUser, auth: Auth) -> R[CurrentProfile]:
    """返回当前登录用户的公开资料、最新资源及个人资料修改申请状态。"""
    return R[CurrentProfile].success(data=await auth.profile(user), datetime_format=DATETIME_FORMAT)


@router.put("/me/profile")
async def update_my_profile(
    data: SelfProfileUpdate, user: CurrentUser, auth: Auth
) -> R[SelfProfileResult]:
    """提交本人姓名与手机号修改，普通用户进入管理员审核队列，管理员直接生效。"""
    result = await auth.update_my_profile(user, data)
    logger.info("提交个人资料修改 user_id=%s applied=%s", user.id, result.applied)
    return R[SelfProfileResult].success(data=result, datetime_format=DATETIME_FORMAT)


@router.delete("/me/profile-request")
async def withdraw_my_profile_request(user: CurrentUser, auth: Auth) -> R[None]:
    """撤回当前账号尚未审核的姓名与手机号修改申请。"""
    await auth.withdraw_my_profile_request(user)
    logger.info("撤回个人资料修改申请 user_id=%s", user.id)
    return R[None].success()


@router.put("/me/avatar")
async def upload_my_avatar(file: UploadFile, user: CurrentUser, auth: Auth) -> R[Profile]:
    """上传或更换当前账号头像，校验通过后立即生效。"""
    max_bytes = auth.settings.avatar_max_mb * 1024 * 1024
    if file.size is not None and file.size > max_bytes:
        raise UploadTooLarge("AVATAR_TOO_LARGE", "Avatar exceeds the size limit.")
    result = await auth.update_my_avatar(user, file.filename or "", file.file)
    logger.info("更新本人头像 user_id=%s", user.id)
    return R[Profile].success(data=result)


@router.delete("/me/avatar")
async def delete_my_avatar(user: CurrentUser, auth: Auth) -> R[Profile]:
    """清除当前账号头像并恢复默认首字徽章。"""
    result = await auth.delete_my_avatar(user)
    logger.info("清除本人头像 user_id=%s", user.id)
    return R[Profile].success(data=result)


@router.put("/password")
async def change_password(data: PasswordChange, user: CurrentUser, auth: Auth) -> R[None]:
    """修改当前账号密码，成功后所有设备均需重新登录。"""
    await auth.change_password(user, data)
    logger.info("已修改密码并撤销会话 user_id=%s", user.id)
    return R[None].success()


@router.post("/logout")
async def logout(auth: Auth, token: BearerToken) -> R[None]:
    """通过访问令牌或刷新令牌撤销当前登录会话。"""
    await auth.logout(token)
    logger.info("已处理退出请求")
    return R[None].success()
