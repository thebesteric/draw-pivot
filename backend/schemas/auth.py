import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import UUID7, AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, SecretStr

from backend.core.tokens import TokenPair
from backend.schemas.rbac import ResourceInfo

CN_PHONE_PATTERN = re.compile(r"^1[3-9]\d{9}$")


def _normalize_optional_text(value: object) -> object:
    """将空字符串或全空白字符串归一化为空值，保留非空值去除首尾空白。"""
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return value


def _validate_display_name(value: str | None) -> str | None:
    """校验用户姓名长度并禁止控制字符。"""
    if value is None:
        return None
    if len(value) > 64 or "\x00" in value:
        raise ValueError("Display name must be at most 64 characters without NUL.")
    return value


def _validate_cn_phone(value: str | None) -> str | None:
    """按中国大陆 11 位手机号规则校验非空手机号。"""
    if value is None:
        return None
    if not CN_PHONE_PATTERN.fullmatch(value):
        raise ValueError("Phone number must be a valid 11-digit Chinese mainland mobile number.")
    return value


OptionalDisplayName = Annotated[
    str | None,
    BeforeValidator(_normalize_optional_text),
    AfterValidator(_validate_display_name),
]
OptionalPhone = Annotated[
    str | None,
    BeforeValidator(_normalize_optional_text),
    AfterValidator(_validate_cn_phone),
]


class Credentials(BaseModel):
    """约束登录凭据的长度，并在对象展示时隐藏密码。"""

    username: str = Field(min_length=1, max_length=64, description="工作台登录用户名")
    password: SecretStr = Field(min_length=1, max_length=256, description="工作台登录密码")


class Profile(BaseModel):
    """定义允许返回的账号资料、头像标识和服务端确认的管理身份。"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID7 = Field(description="用户唯一编号")
    username: str = Field(description="当前登录用户的用户名")
    display_name: str | None = Field(default=None, description="用户真实姓名，未填写时为空")
    phone: str | None = Field(default=None, description="中国大陆 11 位联系手机号，未填写时为空")
    avatar_key: str | None = Field(default=None, description="用户头像存储标识，为空时显示默认首字徽章")
    is_admin: bool = Field(description="是否允许进入管理后台，独立于业务角色与资源授权")
    is_active: bool = Field(default=True, description="账号是否处于启用状态")


class ProfileChangeRequestInfo(BaseModel):
    """返回用户姓名与手机号历史变更及审核申请的变更前后对比。"""

    id: UUID7 = Field(description="资料变更记录唯一编号")
    user_id: UUID7 = Field(description="变更所属的用户编号")
    username: str = Field(description="用户的登录用户名")
    change_source: Literal["self_request", "admin_edit"] = Field(
        default="self_request", description="变更来源：self_request 用户提交申请，admin_edit 管理员直接修改"
    )
    previous_display_name: str | None = Field(default=None, description="变更前的用户姓名快照，未填写时为空")
    previous_phone: str | None = Field(default=None, description="变更前的手机号快照，未填写时为空")
    current_display_name: str | None = Field(default=None, description="用户当前生效的姓名，未填写时为空")
    current_phone: str | None = Field(default=None, description="用户当前生效的手机号，未填写时为空")
    avatar_key: str | None = Field(default=None, description="用户当前头像标识，为空时显示默认首字徽章")
    requested_display_name: str | None = Field(default=None, description="变更后的用户姓名，空值表示清空")
    requested_phone: str | None = Field(default=None, description="变更后的 11 位手机号，空值表示清空")
    status: Literal["pending", "approved", "rejected", "cancelled"] = Field(
        description="记录状态：pending 待审核、approved 已通过、rejected 已驳回、cancelled 已取消"
    )
    review_note: str | None = Field(default=None, description="审核备注、驳回原因或变更说明，未填写时为空")
    created_at: datetime = Field(description="记录创建或提交时间")
    reviewed_at: datetime | None = Field(default=None, description="审核或生效时间，待审核时为空")
    reviewed_by_name: str | None = Field(default=None, description="审核或操作管理员的姓名或用户名，未审核时为空")


class CurrentProfile(Profile):
    """向当前账号返回合并后的生效资源以及个人资料修改申请状态。"""

    resources: list[ResourceInfo] = Field(description="当前生效的去重资源，未授权时为空列表")
    latest_profile_request: ProfileChangeRequestInfo | None = Field(
        default=None, description="当前用户最近一次姓名或手机号修改申请，用于展示待审核或驳回原因"
    )


class SelfProfileUpdate(BaseModel):
    """用户提交个人姓名与手机号修改，普通用户进入审核流程，管理员直接生效。"""

    model_config = ConfigDict(extra="forbid")
    display_name: OptionalDisplayName = Field(default=None, description="期望修改后的用户姓名，留空表示清空")
    phone: OptionalPhone = Field(default=None, description="期望修改后的中国大陆 11 位手机号，留空表示清空")


class SelfProfileResult(BaseModel):
    """反馈个人资料修改是否已立即生效或已提交管理员审核。"""

    applied: bool = Field(description="修改是否已直接生效，普通用户提交审核时为 false")
    profile: Profile = Field(description="当前最新生效的用户资料")
    request: ProfileChangeRequestInfo | None = Field(
        default=None, description="普通用户提交审核后生成的待审核申请，直接生效时为空"
    )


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
