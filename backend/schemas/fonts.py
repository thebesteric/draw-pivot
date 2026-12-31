"""系统、项目与个人字体目录和预览字体依赖的接口契约。"""

from typing import Literal

from pydantic import UUID7, BaseModel, ConfigDict, Field, StrictBool


class FontInfo(BaseModel):
    """提供可管理的字体元数据，隐藏服务器存储路径。"""

    model_config = ConfigDict(from_attributes=True)
    id: UUID7 = Field(description="字体归属编号")
    scope_type: Literal["SYSTEM", "USER", "PROJECT"] = Field(description="目录来源，系统、个人或项目")
    is_blocked: bool = Field(description="此文件是否被管理员全局停用")
    file_name: str = Field(description="文件名，统一为小写")
    font_type: str = Field(description="字体格式，包含 SHX、BIGFONT、TTF、TTC、OTF")
    size_bytes: int = Field(description="文件字节数")
    sha256: str = Field(description="文件内容的 SHA-256 摘要")
    source: str = Field(description="来源为配置目录或上传文件")
    license_confirmed: bool = Field(description="当前归属是否已确认使用授权")
    is_enabled: bool = Field(description="是否已启用")


class PersonalFonts(BaseModel):
    """当前用户可见的个人和系统字体及个人容量。"""

    items: list[FontInfo] = Field(description="本人字体和只读系统字体")
    used_bytes: int = Field(description="个人已用字节数，包含停用项")
    quota_bytes: int = Field(description="当前账号的个人容量上限，单位为字节")


class ProjectFonts(BaseModel):
    """项目成员可见的共享字体，容量按项目归属统计。"""

    items: list[FontInfo] = Field(description="当前项目共享的字体，不含成员的个人字体")
    used_bytes: int = Field(description="已用字节数，包含停用项")
    quota_bytes: int = Field(description="当前项目的容量上限，单位为字节")


class FontUpdate(BaseModel):
    """显式设置当前目录中字体的启用状态。"""

    model_config = ConfigDict(extra="forbid")
    is_enabled: StrictBool = Field(description="是否允许后续预览使用该字体")
    license_confirmed: StrictBool = Field(default=False, description="操作者是否明确确认字体授权")


FontBatchAction = Literal["confirm_license", "enable", "disable", "delete"]


class FontBatchRequest(BaseModel):
    """对当前目录中多选的字体执行批量授权、启用、停用或移除。"""

    model_config = ConfigDict(extra="forbid")
    font_ids: list[UUID7] = Field(min_length=1, max_length=200, description="本次批量处理的字体归属编号列表")
    action: FontBatchAction = Field(
        description="批量操作类型：confirm_license 确认授权、enable 启用、disable 停用、delete 移除"
    )
    license_confirmed: StrictBool = Field(
        default=False, description="操作者是否明确确认所选字体的使用授权声明"
    )
    also_enable: StrictBool = Field(
        default=True, description="仅在 confirm_license 时生效，勾选后同时启用其中处于停用状态的字体"
    )


class FontBatchFailure(BaseModel):
    """记录批量处理中单个字体失败的编号、文件名与原因。"""

    id: UUID7 = Field(description="处理失败的字体归属编号")
    file_name: str | None = Field(default=None, description="字体文件名，未找到记录时为空")
    code: str = Field(description="稳定的英文业务错误码")
    message: str = Field(description="面向用户的失败原因说明")


class FontBatchResult(BaseModel):
    """汇总批量字体操作的成功列表与失败明细，单条失败不影响其余项。"""

    succeeded: list[FontInfo] = Field(default_factory=list, description="本次成功更新的字体记录，批量删除时为空列表")
    deleted_ids: list[UUID7] = Field(default_factory=list, description="批量删除时成功移除的字体归属编号列表")
    failed: list[FontBatchFailure] = Field(default_factory=list, description="处理失败的字体明细列表")


class FontDependency(BaseModel):
    """逐个汇总当前预览实际引用的主字体和大字体。"""

    name: str = Field(description="图纸内引用的字体名或不含路径的文件名")
    status: Literal["available", "missing", "disabled", "invalid", "partial", "limit"] = Field(
        description="字体状态，依次为可用、缺失、停用、文件异常、部分缺字或超出加载预算"
    )
    scope_type: Literal["SYSTEM", "USER", "PROJECT"] | None = Field(default=None, description="匹配来源，未匹配时为空")
    references: int = Field(default=0, description="引用文字段数，线型文字按样式计数")
    missing_samples: list[str] = Field(default_factory=list, description="试绘发现的缺字或不可绘制字符样例，最多八个")
    substitutes: list[str] = Field(default_factory=list, description="关联文字段使用的替代矢量字体文件名")
    browser_count: int = Field(default=0, description="关联文字段中由浏览器显示的数量")
