"""单房间分析和确认共用的源坐标数据契约。"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from backend.domain.cad import Bounds

Coordinate = Annotated[float, Field(ge=-1e12, le=1e12, allow_inf_nan=False, description="源图坐标分量")]
Point = tuple[Coordinate, Coordinate]
Unit = Literal["mm", "cm", "m", "km", "in", "ft", "yd", "custom"]
UNITS_MM = {"mm": 1, "cm": 10, "m": 1000, "km": 1000000, "in": 25.4, "ft": 304.8, "yd": 914.4}


MAX_EXCLUSIONS = 32
WallSource = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S+$", description="原图墙线图元的完整实例路径")]


class Calibration(BaseModel):
    """标定依据只包含已知长度和源直线，比例由服务端重新计算。"""

    entity_id: str = Field(min_length=1, max_length=256, description="标定直线的完整图元实例路径")
    length_mm: float = Field(gt=0, le=1e10, allow_inf_nan=False, description="设计师确认的直线实际长度，单位毫米")


class DrawingBasis(BaseModel):
    """框选和点选共用主图版本与单位依据。"""

    sha256: str = Field(pattern="^[0-9a-f]{64}$", description="对应主图版本的原件摘要")
    unit: Unit | None = Field(default=None, description="设计师选用的源图单位，未确定时只允许分析")
    calibration: Calibration | None = Field(default=None, description="采用自定义比例时的标定依据")

    @model_validator(mode="after")
    def validate_basis(self):
        """校验标定方式是否和单位一致。"""
        if (self.unit == "custom") != (self.calibration is not None):
            raise ValueError("Calibration must match the chosen unit.")
        return self


class RoomBasis(DrawingBasis):
    """只有独立房间可以指定手动排除清单。"""

    excluded_sources: list[WallSource] = Field(
        default_factory=list, max_length=MAX_EXCLUSIONS, description="本房间手动排除的墙线图元实例路径，默认不排除"
    )

    @model_validator(mode="after")
    def validate_sources(self):
        """拒绝重复的排除路径。"""
        if len(set(self.excluded_sources)) != len(self.excluded_sources):
            raise ValueError("Excluded wall sources must be unique.")
        return self


class RoomPoint(RoomBasis, extra="forbid"):
    """提交室内点，不允许客户端替换搜索范围或限制。"""

    point: Point = Field(description="主图世界坐标中的室内点击点，纵轴向上")


class RoomScope(RoomBasis):
    """冻结单次分析的主图版本、选区和单位依据。"""

    selection: Bounds = Field(description="源坐标选区，必须有正宽度和高度")
    seed: Point | None = Field(default=None, description="点选识别的原始室内坐标，框选及历史快照为空")

    @model_validator(mode="after")
    def validate_scope(self):
        """拒绝退化选区及落在范围之外的点击位置。"""
        if not all(-1e12 <= a < b <= 1e12 for a, b in zip(self.selection.min, self.selection.max)):
            raise ValueError("Invalid room selection.")
        if self.seed and not all(a < p < b for a, p, b in zip(self.selection.min, self.seed, self.selection.max, strict=True)):
            raise ValueError("The room point must lie inside the selection.")
        return self


class Opening(BaseModel):
    """洞口沿房间有向边定位，校正边长时保持相对位置。"""

    kind: Literal["door", "window"] = Field(description="门洞或窗洞")
    edge: int = Field(ge=0, lt=128, description="洞口所在边的起点索引，从零开始")
    start: float = Field(ge=0, lt=1, allow_inf_nan=False, description="洞口起点在边上的相对位置")
    end: float = Field(gt=0, le=1, allow_inf_nan=False, description="洞口终点在边上的相对位置")


class RoomShape(BaseModel):
    """顶点按周界顺序保存，最后一条边自动连接首点。"""

    name: str = Field(default="", max_length=120, description="房间名称，候选可留空")
    boundary: list[Point] = Field(default_factory=list, max_length=128, description="源坐标边界顶点，不重复首点")
    openings: list[Opening] = Field(default_factory=list, max_length=64, description="按边定位的门窗洞口")


class Wall(BaseModel):
    """保留选区内的墙线及其在原件中的来源。"""

    start: Point = Field(description="源图墙线起点")
    end: Point = Field(description="源图墙线终点")
    source: str = Field(description="顶层句柄及块实例路径")


class BoundaryIssue(BaseModel):
    """在原图坐标中定位需要核对的局部证据，不作为可保存的房间边界。"""

    code: Literal[
        "GAP",
        "ENDPOINT",
        "INNER_RING",
        "PARTITION",
        "LABELS",
        "SWING",
        "JUNCTION",
        "CONFLICT",
        "COLUMN",
        "FRAME",
        "REVEAL",
        "GLAZING",
        "SEAM",
        "COLUMN_OVERLAP",
        "SHAFT",
        "WALL_BAND",
        "SMALL_SPACE",
    ] = Field(description="边界复核原因码")
    bounds: Bounds = Field(description="原图异常或修复位置的包围盒，单个端点可退化为点")
    sources: list[str] = Field(max_length=16, description="相关墙线、文字或门窗的实例路径，最多十六项")
    label: str | None = Field(default=None, description="多房名冲突时的原图文字，仅供核对")
    width_mm: float | None = Field(default=None, description="已标定缺口或接缝的宽度，单位毫米")


class ReviewTarget(BaseModel):
    """可在当前主图内独立定位的几何疑点，不代表模型结论或排除建议。"""

    source: WallSource = Field(description="原图完整实例路径，保留图块层级")
    code: Literal["INNER_RING"] = Field(default="INNER_RING", description="几何疑点类型，首期为单实例内部闭环")
    bounds: Bounds = Field(description="该内环在原图坐标中的定位范围")
    size_mm: tuple[float, float] = Field(description="图元轴对齐包围盒的宽度与高度，单位毫米")


class RoomResult(BaseModel):
    """识别和校正共用的房间快照，保留计算依据和来源信息。"""

    scope: RoomScope = Field(description="选区及标定依据")
    shape: RoomShape = Field(description="房名、边界和门窗")
    walls: list[Wall] = Field(description="排除后参与分析的原始墙线")
    excluded_walls: list[Wall] = Field(default_factory=list, description="本房间已排除的原始墙段，仅供定位、复核与恢复，历史记录默认为空")
    edge_sources: list[list[str]] = Field(description="各边对应的墙线来源路径，人工新增边可为空")
    opening_sources: list[list[str]] = Field(description="各洞口对应的原图实例路径，人工新增洞口可为空")
    name_source: str | None = Field(description="房名文字的实例路径，手工输入时可为空")
    area_mm2: float | None = Field(description="净面积，单位平方毫米，无法计算时为空")
    to_mm: tuple[float, float, float] | None = Field(description="转为项目毫米坐标的统一缩放系数及横纵平移量")
    to_source: tuple[float, float, float] | None = Field(description="还原到源图坐标的统一缩放系数及横纵平移量")
    notices: list[str] = Field(description="单位、边界或识别范围相关提示码")
    issues: list[BoundaryIssue] = Field(default_factory=list, max_length=8, description="按位置列出的边界复核项，历史记录默认为空")
    review_targets: list[ReviewTarget] = Field(default_factory=list, max_length=8, description="可独立定位的复核对象，历史快照及证据不足时为空")
    rules_version: str = Field(default="room-1", description="识别和容差规则版本")
