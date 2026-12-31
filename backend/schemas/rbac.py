"""系统资源、角色与用户授权的输入输出模型。"""

from enum import StrEnum
from typing import Annotated

from pydantic import UUID7, BaseModel, ConfigDict, Field, RootModel, SecretStr, StrictBool, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00]+$")]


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
    """返回业务角色和该角色直接关联的资源。"""

    id: UUID7 = Field(description="角色编号")


class RoleGrants(BaseModel):
    """完整替换角色资源，要求显式传入资源集合。"""

    model_config = ConfigDict(extra="forbid")
    resource_ids: set[UUID7] = Field(description="角色的新资源编号集合，空集合表示全部移除")


class UserGrants(BaseModel):
    """分别维护角色与直接授权，不将角色继承的权限固化到用户。"""

    model_config = ConfigDict(extra="forbid")
    role_ids: set[UUID7] = Field(description="用户的新角色编号集合，空集合表示移除全部角色")
    resource_ids: set[UUID7] = Field(description="直接授权的资源编号集合，空集合表示移除全部直接授权")


class UserCreate(BaseModel):
    """创建普通账号，不接受客户端传入角色、权限或账号状态。"""

    model_config = ConfigDict(extra="forbid")
    username: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]+$")] = Field(
        min_length=1, max_length=64, description="登录用户名，自动去除首尾空白"
    )
    password: SecretStr = Field(min_length=8, max_length=256, description="初始密码，长度为 8 至 256 个字符")


class AdminUpdate(BaseModel):
    """仅由 root 显式设置管理员身份，禁止通过通用用户编辑或授权传入。"""

    model_config = ConfigDict(extra="forbid")
    is_admin: StrictBool = Field(description="是否授予该用户管理员身份，传 false 时撤销")


class PasswordReset(BaseModel):
    """管理员为其他用户重置密码，调试输出隐藏密码。"""

    model_config = ConfigDict(extra="forbid")
    new_password: SecretStr = Field(min_length=8, max_length=256, description="新密码，长度为 8 至 256 个字符")
