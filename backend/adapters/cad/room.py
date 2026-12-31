"""把已验证的预览几何还原成只读的二维分析输入。"""

import re
from dataclasses import dataclass
from itertools import pairwise
from math import dist
from typing import Literal

from shapely import STRtree, box, linestrings

from backend.domain.cad import Bounds
from backend.domain.room import Point, RoomScope, Wall
from backend.domain.room_recognition import Evidence, RoomError, Symbol
from backend.schemas.cad import CadPreview, SvgEntity

WALL = re.compile(r"WALL|墙", re.IGNORECASE)
DOOR = re.compile(r"DOOR|门", re.IGNORECASE)
WINDOW = re.compile(r"WINDOW|(?:^|[-_])WIN(?:$|[-_])|窗", re.IGNORECASE)
LABEL = re.compile(r"ROOM|NOTE|房名|房间|名称|空间|文字", re.IGNORECASE)
MEASURE = re.compile(r"^[\d\s.,/×x+°±㎡²-]+$|轴号|标高|详见|平面图|天花图|剖面图")
LIMIT = 800
ROOM_NAME = re.compile(r"厅|室|房|间|区|厨房|卫生间|卧|阳台|走廊|书房|包厢")


@dataclass(frozen=True, slots=True)
class WallPath:
    """缓存源坐标顶点，超长路径仅在选区命中时拒绝，避免远处复杂图元阻断分析。"""

    source: str
    points: tuple[Point, ...] | None

    def append_to(self, scope: Bounds, walls: list[Wall]) -> None:
        """按线段包围盒二次过滤跨区域多段线，每次查询生成独立的墙线证据。"""
        if self.points is None:
            raise RoomError("ROOM_TOO_DENSE")
        for a, b in pairwise(self.points):
            if a == b or any(max(a[i], b[i]) < scope.min[i] or min(a[i], b[i]) > scope.max[i] for i in (0, 1)):
                continue
            if len(walls) >= LIMIT:
                raise RoomError("ROOM_TOO_DENSE")
            walls.append(Wall(start=a, end=b, source=self.source))


@dataclass(frozen=True, slots=True)
class RoomLabel:
    """保留候选房名及文字插入点，最终由房间轮廓确定归属。"""

    text: str
    position: Point
    source: str


def classify(entity: SvgEntity) -> WallPath | RoomLabel | Symbol | Literal["curve"] | None:
    """只收录与房间相关的可见实体，避免把门窗符号或曲线控制点当作墙线。"""
    layer = entity.layer
    if entity.text:
        text = entity.text.strip()
        if text and len(text) <= 40 and not MEASURE.search(text) and (LABEL.search(layer) or ROOM_NAME.search(text)):
            return RoomLabel(text, entity.bounds.min, entity.id)
    elif DOOR.search(layer) or WINDOW.search(layer):
        kind = "window" if WINDOW.search(layer) and not DOOR.search(layer) else "door"
        return Symbol(kind, entity.bounds, entity.id)
    elif WALL.search(layer):
        if entity.kind in {"ARC", "SPLINE", "CIRCLE", "ELLIPSE"}:
            return "curve"
        if entity.kind in {"LINE", "LWPOLYLINE", "POLYLINE"}:
            path = entity.path
            if not path.startswith("M") or any(c in path[1:] for c in "MCQ"):
                return "curve"
            if len(path) > 100000:
                return WallPath(entity.id, None)
            points = tuple((float(x), float(y)) for x, y in (pair.split(",") for pair in path[1:].replace("L", " ").split()))
            return WallPath(entity.id, points)
    return None


class RoomIndex:
    """按预览版本构建只读空间索引，与房间选区、标定比例及临时图层开关无关。"""

    def __init__(self, drawing: CadPreview):
        """一次分类并解析墙线，独立保存全图直线长度以支持选区外的标定。"""
        hidden = {layer.name for layer in drawing.layers if layer.off or layer.frozen}
        visible = [not hidden.intersection(style.layers) for style in drawing.styles]
        self._lengths = {}
        records = []
        envelopes = []
        size = 4096
        for entity in drawing.entities:
            if entity.kind == "LINE":
                self._lengths[entity.id] = dist(entity.bounds.min, entity.bounds.max)
                size += 160 + 4 * len(entity.id)
            if not visible[entity.style_id]:
                continue
            record = classify(entity)
            if record is None:
                continue
            records.append(record)
            envelopes.append((entity.bounds.min, entity.bounds.max))
            # 保守估算 Python 对象、源路径、坐标及 GEOS 空间索引的常驻开销。
            size += 1200 + 4 * len(entity.id)
            if isinstance(record, WallPath) and record.points:
                size += 128 * len(record.points)
        self.estimated_bytes = size
        self._records = tuple(records)
        # STRtree 只查询包围盒，两角足以表达线、面及文字点的范围，不能对角线做精确相交判断。
        self._tree = STRtree(linestrings(envelopes) if envelopes else [])

    def collect(self, scope: RoomScope) -> Evidence:
        """按源图顺序返回独立证据，保证空间树内部顺序不影响重名、重复符号和边界选择。"""
        evidence = Evidence()
        if scope.calibration:
            evidence.reference_length = self.reference_length(scope.calibration.entity_id)
        region = box(*scope.selection.min, *scope.selection.max)
        for index in sorted(self._tree.query(region)):
            record = self._records[index]
            if isinstance(record, WallPath):
                record.append_to(scope.selection, evidence.walls)
            elif isinstance(record, Symbol):
                evidence.symbols.append(Symbol(record.kind, record.bounds.model_copy(), record.source))
            elif isinstance(record, RoomLabel):
                evidence.labels.append((record.text, record.position, record.source))
            else:
                evidence.curved = True
            if len(evidence.symbols) > LIMIT or len(evidence.labels) > LIMIT:
                raise RoomError("ROOM_TOO_DENSE")
        return evidence

    def reference_length(self, entity_id: str) -> float | None:
        """按完整实例路径取标定直线长度，点选前无需构造临时选区。"""
        return self._lengths.get(entity_id)
