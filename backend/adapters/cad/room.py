"""把已验证的预览几何还原成只读的二维分析输入。"""

import re
from dataclasses import dataclass, replace
from itertools import pairwise
from math import dist
from typing import Literal

from shapely import STRtree, box, linestrings

from backend.adapters.cad.room_swing import swing_symbols
from backend.domain.cad import Bounds
from backend.domain.room import Point, RoomScope, Wall
from backend.domain.room_columns import Column
from backend.domain.room_plans import MAX_SEGMENTS, PlanEvidence, PlanTitle
from backend.domain.room_recognition import MAX_WALLS, Evidence, RoomError, Symbol
from backend.domain.room_screening import SHAFT_NAMES, ShaftOutline
from backend.schemas.cad import CadPreview, SvgEntity

WALL = re.compile(r"WALL|墙|隔断|(?:^|[-_ .])(?:PARTITION|PARTN)(?:$|[-_ .])", re.IGNORECASE)
DOOR = re.compile(r"DOOR|门|(?:^|[-_ .])DR(?:$|[-_ .])", re.IGNORECASE)
WINDOW = re.compile(r"WINDOW|(?:^|[-_ .])(?:WIN|WIND|GLAZ|GLAZING)(?:$|[-_ .])|窗", re.IGNORECASE)
IGNORE = re.compile(r"家具|标注|尺寸|门牌|编号|FURN|(?:^|[-_ .])(?:TEXT|DIM|ANNO|NOTE)(?:$|[-_ .])", re.IGNORECASE)
LABEL = re.compile(r"ROOM|NOTE|房名|房间|名称|空间|文字", re.IGNORECASE)
MEASURE = re.compile(r"^[\d\s.,/×x+°±㎡²-]+$|轴号|标高|详见|平面图|天花图|剖面图")
PLAN_TITLE = re.compile(r"平面(?:布置|布局|方案)?图|平面布置|FLOOR[ -]?PLAN", re.IGNORECASE)
COLUMN = re.compile(r"(?:^|[-_ .])(?:COLUMN|COL)(?:$|[-_ .])|结构柱|混凝土柱|^柱$", re.IGNORECASE)
SHAFT_LAYER = re.compile(r"(?:^|[-_ .])(?:SHAFT|烟道|管井|井道|风井|电梯井)(?:$|[-_ .])", re.IGNORECASE)
LIMIT = MAX_WALLS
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


def classify(entity: SvgEntity, layers: tuple[str, ...] = ()) -> WallPath | Column | RoomLabel | ShaftOutline | Symbol | Literal["curve"] | None:
    """只收录与房间相关的可见实体，避免把门窗符号或曲线控制点当作墙线。"""
    layer = entity.layer
    if entity.text:
        text = entity.text.strip()
        if text and len(text) <= 40 and not MEASURE.search(text) and (LABEL.search(layer) or ROOM_NAME.search(text) or text in SHAFT_NAMES):
            return RoomLabel(text, entity.bounds.min, entity.id)
        return None
    if IGNORE.search(layer):
        return None
    # 只保留闭合的直线轮廓，避免用散线、填充或跨区包围盒推断整间用途。
    if SHAFT_LAYER.search(layer) and entity.kind in {"LWPOLYLINE", "POLYLINE"} and not WALL.search(layer):
        path = entity.path
        if path.startswith("M") and len(path) < 4096 and not any(c in path[1:] for c in "MCQ"):
            vertices = path[1:].replace("L", " ").split()
            if len(vertices) >= 4 and vertices[0] == vertices[-1] and all(a < b for a, b in zip(entity.bounds.min, entity.bounds.max)):
                return ShaftOutline(entity.id, entity.bounds)
        return None
    # 零层的块内轮廓可继承明确的门窗语义，普通块不能据父级墙层将装饰线提升为墙。
    if layer == "0":
        layer = next((name for name in layers if not IGNORE.search(name) and (DOOR.search(name) or WINDOW.search(name))), layer)
    if DOOR.search(layer) or WINDOW.search(layer):
        kind = "window" if WINDOW.search(layer) and not DOOR.search(layer) else "door"
        return Symbol(kind, entity.bounds, entity.id, layer=layer, primitive=entity.kind)
    elif COLUMN.search(layer):
        # 柱轮廓作为独立证据保存，不参与整图墙线分区，也不能把家具或柱标注当结构柱。
        if (
            entity.kind in {"LWPOLYLINE", "POLYLINE"}
            and entity.path.startswith("M")
            and len(entity.path) < 1024
            and not any(c in entity.path[1:] for c in "MCQ")
        ):
            points = tuple((float(x), float(y)) for x, y in (pair.split(",") for pair in entity.path[1:].replace("L", " ").split()))
            if len(points) == 5 and points[0] == points[-1]:
                return Column(entity.id, points)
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
        self._titles = []
        records = []
        possible_leaves = []
        envelopes = []
        size = 4096
        for entity in drawing.entities:
            if entity.kind == "LINE":
                self._lengths[entity.id] = dist(entity.bounds.min, entity.bounds.max)
                size += 160 + 4 * len(entity.id)
            if not visible[entity.style_id]:
                continue
            layers = drawing.styles[entity.style_id].layers
            # 图名通常在标注层，单独收集，不作为房名或墙线参与构面。
            if entity.text and len(entity.text) <= 80 and PLAN_TITLE.search(entity.text):
                self._titles.append(PlanTitle(text=entity.text.strip(), position=entity.bounds.min, source=entity.id))
                size += 512
            record = classify(entity, layers)
            # 显式门层也可能只画了两扇各自的轮廓，需要同样的开合证据才能合为一个门洞。
            if (
                (record is None or isinstance(record, Symbol) and record.kind == "door")
                and entity.kind in {"LWPOLYLINE", "POLYLINE", "ARC"}
                and not any(IGNORE.search(name) for name in (entity.layer, *layers))
            ):
                possible_leaves.append(entity)
            if record is None:
                continue
            records.append(record)
            envelopes.append((entity.bounds.min, entity.bounds.max))
            # 保守估算 Python 对象、源路径、坐标及 GEOS 空间索引的常驻开销。
            size += 1200 + 4 * len(entity.id)
            if isinstance(record, WallPath) and record.points:
                size += 128 * len(record.points)
        for symbol in swing_symbols(possible_leaves):
            records.append(symbol)
            envelopes.append((symbol.bounds.min, symbol.bounds.max))
            size += 1500 + sum(4 * len(key) for key in symbol.sources)
        self.estimated_bytes = size
        self._records = tuple(records)
        # STRtree 只查询包围盒，两角足以表达线、面及文字点的范围，不能对角线做精确相交判断。
        self._tree = STRtree(linestrings(envelopes) if envelopes else [])

    def plan_evidence(self) -> PlanEvidence:
        """只遍历已缓存的可见墙段和文字，分区无需整图构面或突破单间分析上限。"""
        data = PlanEvidence(titles=self._titles[:512], limited=len(self._titles) > 512)
        for record in self._records:
            if isinstance(record, RoomLabel):
                if len(data.labels) < 4096:
                    data.labels.append((record.text, record.position))
                else:
                    data.limited = True
            elif isinstance(record, WallPath):
                if record.points is None:
                    data.limited = True
                    continue
                for a, b in pairwise(record.points):
                    if a == b:
                        continue
                    # 缺少剩余投影时无法证明空带贯穿全图，放弃自动分割并提示框选。
                    if len(data.walls) >= MAX_SEGMENTS:
                        return PlanEvidence(limited=True)
                    data.walls.append(((min(a[0], b[0]), min(a[1], b[1])), (max(a[0], b[0]), max(a[1], b[1]))))
        return data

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
            elif isinstance(record, Column):
                evidence.columns.append(record)
                if len(evidence.columns) * 4 > LIMIT:
                    raise RoomError("ROOM_TOO_DENSE")
            elif isinstance(record, ShaftOutline):
                evidence.shafts.append(record)
                if len(evidence.shafts) > LIMIT:
                    raise RoomError("ROOM_TOO_DENSE")
            elif isinstance(record, Symbol):
                evidence.symbols.append(replace(record, bounds=record.bounds.model_copy()))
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
