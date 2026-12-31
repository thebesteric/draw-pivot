from datetime import datetime
from typing import Literal

from pydantic import UUID7, BaseModel, ConfigDict, Field, SecretStr

from backend.core.tokens import TokenPair
from backend.schemas.rbac import ResourceInfo


class Credentials(BaseModel):
    """约束登录凭据的长度，并在对象展示时隐藏密码。"""

    username: str = Field(min_length=1, max_length=64, description="工作台登录用户名")
    password: SecretStr = Field(min_length=1, max_length=256, description="工作台登录密码")


class Profile(BaseModel):
    """定义允许返回的账号资料和服务端确认的管理身份。"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID7 = Field(description="用户唯一编号")
    username: str = Field(description="当前登录用户的用户名")
    is_admin: bool = Field(description="是否允许进入管理后台，独立于业务角色与资源授权")


class CurrentProfile(Profile):
    """向当前账号返回由角色与直接授权合并得到的资源。"""

    resources: list[ResourceInfo] = Field(description="当前生效的去重资源，未授权时为空列表")


class PasswordChange(BaseModel):
    """修改本人密码时校验原密码，隐藏凭据原文。"""

    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr = Field(min_length=1, max_length=256, description="当前登录密码")
    new_password: SecretStr = Field(min_length=8, max_length=256, description="新密码，长度为 8 至 256 个字符")


class TokenResponse(BaseModel):
    """返回用于请求头的双令牌及各自到期时间，调试输出隐藏令牌原文。"""

    token_type: Literal["Bearer"] = Field(default="Bearer", description="Authorization 请求头使用的认证方案")
    access_token: str = Field(repr=False, description="访问受保护接口时使用的 JWT 访问令牌")
    refresh_token: str = Field(repr=False, description="换取新双令牌的一次性刷新令牌")
    access_expires_at: datetime = Field(description="本次签发的访问令牌到期时间")
    refresh_expires_at: datetime = Field(description="本次登录允许刷新令牌的截止时间")

    @classmethod
    def from_pair(cls, pair: TokenPair):
        """将服务层签发结果转换为前端和外部客户端共用的响应。"""
        return cls(
            access_token=pair.access,
            refresh_token=pair.refresh,
            access_expires_at=pair.access_expires,
            refresh_expires_at=pair.refresh_expires,
        )


class LoginResponse(TokenResponse):
    """登录成功时同时返回用户资料，避免客户端额外请求个人信息。"""

    user: CurrentProfile = Field(description="登录成功后返回的用户资料和生效资源")
