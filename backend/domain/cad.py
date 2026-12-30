from typing import Literal

from pydantic import BaseModel, Field


class Bounds(BaseModel):
    """用源图坐标系下的最小点和最大点表示矩形范围。"""

    min: tuple[float, float] = Field(description="源图范围的最小坐标，依次为 X 和 Y")
    max: tuple[float, float] = Field(description="源图范围的最大坐标，依次为 X 和 Y")


class Issue(BaseModel):
    """描述预检问题及其阻止执行的操作。"""

    code: str = Field(description="标识预检问题类型的业务错误码")
    message: str = Field(description="向设计师展示的问题说明和处理建议")
    blocks: list[str] = Field(description="问题解决前禁止执行的操作列表")


class InspectionReport(BaseModel):
    """汇总源图元数据、图元统计、外部依赖及预检问题。"""

    schema_version: Literal[1] = Field(default=1, description="预检报告的数据结构版本号")
    source_id: str = Field(description="接受预检的源图文件编号")
    adapter: str = Field(description="执行预检的 CAD 适配器名称")
    dwg_version: str | None = Field(description="源图的 DWG 文件格式版本，无法识别时为空")
    source_unit: str | None = Field(description="源图使用的长度单位，尚未确认时为空")
    bounds_source: Bounds | None = Field(description="源图坐标系中的图形边界，无法确定时为空")
    layers: list[str] | None = Field(description="源图图层名称列表，未读取时为空")
    layouts: list[str] | None = Field(description="源图布局名称列表，未读取时为空")
    entity_counts: dict[str, int] | None = Field(description="按图元类型统计的数量，未统计时为空")
    dependencies: list[str] | None = Field(description="源图引用的外部资源列表，未检查时为空")
    unsupported_objects: list[str] | None = Field(description="适配器无法处理的图纸对象列表，未检查时为空")
    issues: list[Issue] = Field(description="预检发现的问题列表，未发现问题时返回空列表")
