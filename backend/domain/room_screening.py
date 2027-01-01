"""单间和批量共用的非房间证据与小空间筛查，只提供复核依据。"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from shapely import Geometry, Polygon, box
from shapely import Point as Position

from backend.domain.cad import Bounds
from backend.domain.room import BoundaryIssue
from backend.domain.room_walls import WallTolerance

if TYPE_CHECKING:
    from backend.domain.room_recognition import Evidence

MIN_AREA_MM2 = 1_000_000
CLEARANCE_MM = 250
SHAFT_NAMES = frozenset({"井道", "管井", "管道井", "水井", "电井", "强电井", "弱电井", "风井", "烟道", "排烟井", "电梯井", "竖井"})


@dataclass(frozen=True, slots=True)
class ShaftOutline:
    """明确井道层的闭合多段线范围，只作定位，不参与补墙。"""

    source: str
    bounds: Bounds


def undersized(face: Geometry, core: Geometry, scale: float) -> bool:
    """沿用点选净面积和净宽下限，容忍大坐标换算在临界面积处的浮点误差。"""
    return core.is_empty or face.area * scale**2 < MIN_AREA_MM2 - 1e-6


def screen_face(face: Polygon, evidence: "Evidence", scale: float, tolerance: WallTolerance, has_door: bool, point: bool) -> list[BoundaryIssue]:
    """优先核查直接结构证据。无名无门才用形状或图层推断风险，所有疑点均保留定位。"""
    bounds = Bounds(min=face.bounds[:2], max=face.bounds[2:])
    labels = [(text, key) for text, p, key in evidence.labels if face.contains(Position(p))]
    issues = []
    # 不把电梯间、强电、管井旁的房间等近似文字当作井道名称。
    for text, source in labels:
        if text in SHAFT_NAMES:
            issues.append(BoundaryIssue(code="SHAFT", bounds=bounds, sources=[source], label=text))
            break
    if not labels and not has_door:
        for shaft in evidence.shafts:
            if face.covers(box(*shaft.bounds.min, *shaft.bounds.max)):
                issues.append(BoundaryIssue(code="SHAFT", bounds=shaft.bounds, sources=[shaft.source]))
                break
    # 柱与真实房间共边允许通过。只有柱体侵入净轮廓超过既有容差才需要重新核对。
    if evidence.columns:
        inside = face.buffer(-tolerance.distance)
        for column in evidence.columns:
            rect = column.rectangle(scale)
            if rect and rect.intersects(bounds) and inside.intersection(box(*rect.min, *rect.max)).area > 0:
                issues.append(BoundaryIssue(code="COLUMN_OVERLAP", bounds=rect, sources=[column.source]))
                break
    if issues or not point:
        return issues
    radius = CLEARANCE_MM / scale
    core = face.buffer(-radius)
    if undersized(face, core, scale):
        # 带门或有房名的小空间必须可以定位和描边，不能按无名细墙带静默跳过。
        issues.append(BoundaryIssue(code="SMALL_SPACE", bounds=bounds, sources=[key for _, key in labels[:16]]))
    elif not labels and not has_door and not face.equals(face.envelope):
        # 不规则墙带的局部加宽可能容下一个内点，但去掉细长分支后不足原有面积门槛。
        usable = core.buffer(radius, join_style="mitre").intersection(face)
        if undersized(usable, core, scale):
            issues.append(BoundaryIssue(code="WALL_BAND", bounds=bounds, sources=[]))
    return issues
