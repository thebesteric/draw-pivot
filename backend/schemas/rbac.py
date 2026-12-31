"""系统资源、角色与用户授权的输入输出模型。"""

import re
from enum import StrEnum
from typing import Annotated

from pydantic import (
    UUID7,
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    RootModel,
    SecretStr,
    StrictBool,
    StringConstraints,
)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00]+$")]
_CN_PHONE = re.compile(r"^1[3-9]\d{9}$")


def _clean_optional(value: object) -> object:
    """去除首尾空白并将空字符串转换为空值。"""
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return value


def _check_display_name(value: str | None) -> str | None:
    """校验可选用户姓名长度并禁止 NUL 字符。"""
    if value is None:
        return None
    if len(value) > 64 or "\x00" in value:
        raise ValueError("Display name must be at most 64 characters without NUL.")
    return value


def _check_cn_phone(value: str | None) -> str | None:
    """校验可选的中国大陆 11 位手机号格式。"""
    if value is None:
        return None
    if not _CN_PHONE.fullmatch(value):
        raise ValueError("Phone number must be a valid 11-digit Chinese mainland mobile number.")
    return value


OptionalDisplayName = Annotated[str | None, BeforeValidator(_clean_optional), AfterValidator(_check_display_name)]
OptionalPhone = Annotated[str | None, BeforeValidator(_clean_optional), AfterValidator(_check_cn_phone)]


class Directory[T](RootModel[list[T]]):
    """用根模型保留数组结构，防止 R 的序列化器把空目录转换为 null。"""

    root: list[T] = Field(description="后台目录中的记录，暂无记录时返回空数组")


class ResourceTypeEnum(StrEnum):
    """定义可识别的资源类型，新增类型不需要修改数据库列。"""

    MENU = "menu"
    BUTTON = "button"


class ResourceCreate(BaseModel):
    """登记业务资源标识和展示信息。"""

    model_config = ConfigDict(extra="forbid")
    resource_name: Name = Field(description="唯一资源名称")
    resource_type: ResourceTypeEnum = Field(description="资源类型，menu 为菜单，button 为按钮")
    resource_value: str = Field(
        min_length=1, max_length=512, pattern=r"^[^\s\x00]+$", description="菜单路径或按钮权限标识，不含空白"
    )
    description: str | None = Field(default=None, max_length=256, pattern=r"^[^\x00]*$", description="可选资源说明")


class ResourceInfo(ResourceCreate):
    """返回资源编号及其公开定义。"""

    model_config = ConfigDict(from_attributes=True)
    id: UUID7 = Field(description="资源编号")


class RoleCreate(BaseModel):
    """按业务需要创建角色并指定初始资源。"""

    model_config = ConfigDict(extra="forbid")
    role_name: Name = Field(description="唯一角色名称")
    role_desc: str | None = Field(default=None, max_length=256, pattern=r"^[^\x00]*$", description="可选角色说明")
    resource_ids: set[UUID7] = Field(default_factory=set, description="角色授予的资源编号，省略时无资源")


class RoleInfo(RoleCreate):
    """返回业务角色、直接关联的资源以及已分配的成员数量。"""

    id: UUID7 = Field(description="角色编号")
    user_count: int = Field(default=0, ge=0, description="当前关联该角色的账号数量")


class RoleGrants(BaseModel):
    """完整替换角色资源，要求显式传入资源集合。"""

    model_config = ConfigDict(extra="forbid")
    resource_ids: set[UUID7] = Field(description="角色的新资源编号集合，空集合表示全部移除")


class UserGrants(BaseModel):
    """分别维护角色与直接授权，不将角色继承的权限固化到用户。"""

    model_config = ConfigDict(extra="forbid")
    role_ids: set[UUID7] = Field(description="用户的新角色编号集合，空集合表示移除全部角色")
    resource_ids: set[UUID7] = Field(description="直接授权的资源编号集合，空集合表示移除全部直接授权")


class UserSummary(BaseModel):
    """管理后台用户列表行数据，汇总账号资料、角色名称与待审资料状态。"""

    id: UUID7 = Field(description="用户唯一编号")
    username: str = Field(description="登录用户名")
    display_name: str | None = Field(default=None, description="用户真实姓名，未填写时为空")
    phone: str | None = Field(default=None, description="中国大陆 11 位联系手机号，未填写时为空")
    avatar_key: str | None = Field(default=None, description="用户头像存储标识，为空时显示默认首字徽章")
    is_admin: bool = Field(description="是否具备管理后台访问权限")
    is_active: bool = Field(default=True, description="账号是否处于启用状态")
    role_ids: list[UUID7] = Field(default_factory=list, description="用户关联的业务角色编号列表")
    role_names: list[str] = Field(default_factory=list, description="用户关联的业务角色名称列表")
    has_pending_request: bool = Field(default=False, description="是否存在待管理员审核的资料修改申请")


class UserCreate(BaseModel):
    """创建普通账号，可附带可选的真实姓名和手机号，禁止传入角色、权限或账号状态。"""

    model_config = ConfigDict(extra="forbid")
    username: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]+$")] = Field(
        min_length=1, max_length=64, description="登录用户名，自动去除首尾空白"
    )
    password: SecretStr = Field(min_length=8, max_length=256, description="初始密码，长度为 8 至 256 个字符")
    display_name: OptionalDisplayName = Field(default=None, description="用户真实姓名，选填，最多 64 个字符")
    phone: OptionalPhone = Field(default=None, description="中国大陆 11 位联系手机号，选填")


class UserProfileUpdate(BaseModel):
    """管理员直接维护其他用户的真实姓名与手机号。"""

    model_config = ConfigDict(extra="forbid")
    display_name: OptionalDisplayName = Field(default=None, description="用户真实姓名，留空表示清空")
    phone: OptionalPhone = Field(default=None, description="中国大陆 11 位联系手机号，留空表示清空")


class ProfileReviewDecision(BaseModel):
    """管理员对普通用户的姓名与手机号修改申请作出通过或驳回决定。"""

    model_config = ConfigDict(extra="forbid")
    approved: StrictBool = Field(description="是否通过该资料修改申请，传 false 表示驳回")
    review_note: Annotated[str | None, BeforeValidator(_clean_optional)] = Field(
        default=None, max_length=256, pattern=r"^[^\x00]*$", description="可选的审核备注或驳回原因"
    )


class AdminUpdate(BaseModel):
    """仅由 root 显式设置管理员身份，禁止通过通用用户编辑或授权传入。"""

    model_config = ConfigDict(extra="forbid")
    is_admin: StrictBool = Field(description="是否授予该用户管理员身份，传 false 时撤销")


class PasswordReset(BaseModel):
    """管理员为其他用户重置密码，调试输出隐藏密码。"""

    model_config = ConfigDict(extra="forbid")
    new_password: SecretStr = Field(min_length=8, max_length=256, description="新密码，长度为 8 至 256 个字符")
