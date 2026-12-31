from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field


class Bounds(BaseModel):
    """用源图坐标系下的最小点和最大点表示矩形范围。"""

    min: tuple[float, float] = Field(description="源图范围的最小坐标，依次为 X 和 Y")
    max: tuple[float, float] = Field(description="源图范围的最大坐标，依次为 X 和 Y")

    def intersects(self, other: "Bounds") -> bool:
        """按源坐标包围盒相交规则筛选图元，包含与选区边界相切的情况。"""
        return all(self.min[i] <= other.max[i] and self.max[i] >= other.min[i] for i in (0, 1))


class LinearGradient(BaseModel):
    """双颜色线性渐变在源图中的方向和端点颜色。"""

    start: tuple[float, float] = Field(description="渐变起点的世界坐标")
    end: tuple[float, float] = Field(description="渐变终点的世界坐标")
    first: str = Field(pattern=r"^#[0-9a-fA-F]{6}$", description="渐变起点的十六进制颜色")
    last: str = Field(pattern=r"^#[0-9a-fA-F]{6}$", description="渐变终点的十六进制颜色")


class Pen(BaseModel, frozen=True):
    """记录与设备无关的源图画笔参数。"""

    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$", description="解析真彩色或索引色后的十六进制颜色")
    linetype: str = Field(description="解析继承关系后的线型名称")
    weight_mm: float = Field(ge=0, allow_inf_nan=False, description="线宽，单位毫米，零表示最细线")


class CadLayer(Pen):
    """保留源图层画笔及初始显隐状态。"""

    name: str = Field(description="源图层名，保持原始大小写")
    off: bool = Field(description="图层在原图中是否关闭")
    frozen: bool = Field(description="图层在模型空间是否冻结")
    locked: bool = Field(description="图层在原图中是否锁定")


class FontStyle(BaseModel, frozen=True):
    """保存文字样式及本地字体替代策略，禁止传递外部字体路径。"""

    source: str = Field(description="原始字体和大字体的文件名，未指定时为文字样式名")
    family: Literal["hei", "song", "fang", "kai", "sans", "arial"] = Field(description="前端白名单中的字体族")
    substitute: bool = Field(description="是否采用替代字体映射，包括 SHX 和未知字体")
    anchor: Literal["start", "middle", "end"] = Field(description="以插入点为基准的水平对齐方式")
    baseline: Literal["alphabetic", "central", "text-before-edge", "text-after-edge"] = Field(
        description="首行文字基线"
    )
    width: float = Field(gt=0, allow_inf_nan=False, description="文字宽度比例")
    bold: bool = Field(description="文字样式是否加粗")
    italic: bool = Field(description="文字样式是否为斜体")
    vertical: bool = Field(default=False, description="是否按竖向字列近似排版，独立于图元旋转角度")


class LineLabel(BaseModel, frozen=True):
    """描述复杂线型一个周期内的一处文字标记，长度已换算到源图单位。"""

    text: str = Field(min_length=1, max_length=128, description="线型内嵌的纯文本")
    phase: float = Field(ge=0, description="从周期起点沿线到标记基点的距离")
    offset: tuple[float, float] = Field(description="沿切线和法线的文字偏移量")
    height: float = Field(gt=0, description="标记文字的实际字高")
    rotation: float = Field(description="文字旋转角度，单位为度")
    absolute: bool = Field(description="是否相对世界坐标轴固定方向")
    font: FontStyle = Field(description="线型引用的文字样式")


class EntityStyle(Pen):
    """展开图块后共享的画笔和显示依赖。"""

    layers: tuple[str, ...] = Field(min_length=1, description="首项为实际图层，其余为控制可见性的外层图块图层")
    dashes: tuple[float, ...] = Field(default=(), description="按源图单位交替记录线段和间隔，空表示连续线")
    font: FontStyle | None = Field(default=None, description="文字样式，非文字对象为空")
    labels: tuple[LineLabel, ...] = Field(default=(), description="线型周期内的文字列表，简单线型为空")


@dataclass(slots=True)
class Geometry:
    """保留源图对象路径、二维路径控制点或文字锚点，独立于具体 CAD 引擎。"""

    id: str
    handle: str
    layer: str
    kind: str
    bounds: Bounds
    points: list[tuple[float, float]]
    style: EntityStyle
    text: str | None = None
    height: float | None = None
    angle: float = 0
    # 曲线路径按点记录移至、直线、二次和三次曲线指令，空串表示普通折线。
    commands: str = ""
    # 图案线是预览派生数据，单独存放以保留填充边界和孔洞。
    pattern_lines: list[tuple[float, float, float, float]] | None = None
    gradient: LinearGradient | None = None
    line_marks: list[tuple[int, float, float, float]] | None = None


class Issue(BaseModel):
    """描述预检问题及其阻止执行的操作。"""

    code: str = Field(description="标识预检问题类型的业务错误码")
    message: str = Field(description="向设计师展示的问题说明和处理建议")
    blocks: list[str] = Field(description="问题解决前禁止执行的操作列表")


class DiagnosticObject(BaseModel):
    """单次解析异常或降级的对象来源，路径仅在同一份解析快照内有效。"""

    category: Literal["failed", "approximate"] = Field(description="问题类别，分别表示未显示和近似显示")
    reason: str = Field(description="可按原因分组的诊断代码")
    handle: str = Field(description="模型空间顶层句柄，缺失时使用遍历编号")
    path: str = Field(description="包含块实例路径的对象编号，定位图元时等于预览图元编号")
    layers: tuple[str, ...] = Field(description="首项为实际图层，后续为影响可见性的上级图层")
    kind: str = Field(description="问题对象的原始类型")
    location: Literal["entity", "bounds", "source"] = Field(description="定位方式，分别为图元、可信范围和仅来源")
    bounds: Bounds | None = Field(default=None, description="仅范围定位时提供的世界坐标包围盒")


class InspectionReport(BaseModel):
    """汇总源图元数据、图元统计、外部依赖及预检问题。"""

    schema_version: Literal[1] = Field(default=1, description="预检报告的数据结构版本号")
    source_id: str = Field(description="接受预检的源图文件编号")
    source_sha256: str | None = Field(default=None, description="已核验的原件版本摘要，直接读取交换文件时为空")
    adapter: str = Field(description="执行预检的 CAD 适配器名称")
    dwg_version: str | None = Field(description="源图的 DWG 文件格式版本，无法识别时为空")
    source_unit: str | None = Field(description="源图使用的长度单位，尚未确认时为空")
    bounds_source: Bounds | None = Field(description="源图坐标系中的图形边界，无法确定时为空")
    layers: list[str] | None = Field(description="源图图层名称列表，未读取时为空")
    layouts: list[str] | None = Field(description="源图布局名称列表，未读取时为空")
    entity_counts: dict[str, int] | None = Field(description="按图元类型统计的数量，未统计时为空")
    dependencies: list[str] | None = Field(description="源图引用的外部资源列表，未检查时为空")
    unsupported_objects: list[str] | None = Field(description="适配器无法处理的图纸对象列表，未检查时为空")
    rendered_counts: dict[str, int] = Field(
        default_factory=dict, description="图块展开后各类型已提取的图元数量，包含可切换的定义点"
    )
    ignored_counts: dict[str, int] = Field(
        default_factory=dict, description="按原因统计的正常省略数量，例如空属性和隐藏属性"
    )
    failed_counts: dict[str, int] = Field(default_factory=dict, description="按对象类型统计的未能解析次数")
    approximate_counts: dict[str, int] = Field(default_factory=dict, description="按原因统计的降级显示次数")
    objects: list[DiagnosticObject] = Field(default_factory=list, description="限量保留的诊断对象，与报告共用原件版本")
    omitted_counts: dict[str, int] = Field(default_factory=dict, description="按问题类别统计超过明细上限的次数")
    issues: list[Issue] = Field(description="预检发现的问题列表，未发现问题时返回空列表")


@dataclass(slots=True)
class CadDocument:
    """在单次解析中共享预检报告和选区内的源图几何。"""

    report: InspectionReport
    entities: list[Geometry]
    layers: list[CadLayer] = field(default_factory=list)
