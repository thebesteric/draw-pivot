from pydantic import BaseModel, Field

from backend.domain.cad import Bounds, CadLayer, EntityStyle, InspectionReport, LinearGradient
from backend.schemas.fonts import FontDependency


class SvgEntity(BaseModel):
    """只传递 SVG 几何参数和文本，不允许图纸提供可执行的标签或属性。"""

    id: str = Field(description="当前文件内唯一的图元标识，包含块实例路径")
    handle: str = Field(description="用于定位原始对象的顶层句柄")
    layer: str = Field(description="继承块参照后的实际图层")
    style_id: int = Field(ge=0, description="当前预览样式表的零起始索引")
    kind: str = Field(description="展开后的图元类型")
    bounds: Bounds = Field(description="源图坐标中的图元包围盒，文字按插入点定位")
    path: str = Field(description="源图坐标中的 SVG 路径，文字图元为空字符串")
    text: str | None = Field(default=None, description="纯文本内容，非文字图元为空")
    height: float | None = Field(default=None, description="原始文字高度，非文字图元为空")
    angle: float = Field(default=0, description="文字逆时针旋转角度，单位为度")


class SvgGlyph(BaseModel):
    """字体按单位字高输出轮廓或笔画，同一字体的相同字符只传输一次。"""

    path: str = Field(description="单位字高下的矢量字形路径")
    filled: bool = Field(description="是否使用填充轮廓，关闭时绘制单线笔画")


class CadPreview(BaseModel):
    """包含预检结果和模型空间中可定位的 SVG 图元。"""

    report: InspectionReport = Field(description="整张图纸的预检报告")
    layers: list[CadLayer] = Field(description="模型空间图层及源图可见性和默认画笔")
    styles: list[EntityStyle] = Field(description="按首次使用顺序去重的图元样式表")
    entities: list[SvgEntity] = Field(description="当前选区内的图元，未框选时为全部可预览图元")
    patterns: dict[str, str] = Field(default_factory=dict, description="以图元编号索引的裁剪后图案线，填充轮廓保留在图元路径中")
    gradients: dict[str, LinearGradient] = Field(default_factory=dict, description="按填充图元编号索引的线性渐变")
    line_marks: dict[str, list[tuple[int, float, float, float]]] = Field(
        default_factory=dict, description="图元对应的线型文字位置，每项为文字索引、源坐标 X、Y 和角度"
    )
    glyphs: list[SvgGlyph] = Field(default_factory=list, description="本次预览实际使用的矢量字形表")
    font_revision: str = Field(default="", description="本次预览使用的有效字体目录版本，离线解析时为空")
    font_dependencies: list[FontDependency] = Field(default_factory=list, description="逐项展示本次图纸的字体依赖及替代情况")
    runs: dict[str, list[tuple[int, float, float]]] = Field(
        default_factory=dict, description="文字图元或线型标记的字形索引和相对位置，缺失时使用本机字体"
    )
    font_usage: dict[str, tuple[int, int, int]] = Field(
        default_factory=dict, description="各字体按原字形、替代矢量字形、本机字体统计文字段数，线型文字按样式计数"
    )
    substitutions: dict[str, str] = Field(default_factory=dict, description="使用替代矢量字形的文字编号及其替代字体文件名")
