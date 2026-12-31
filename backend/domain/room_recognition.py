"""在源图分析副本上构造单房间，保留墙线、洞口和房名的证据。"""

from dataclasses import dataclass, field
from math import isfinite
from typing import Literal

from shapely import LineString, Polygon, box, unary_union
from shapely import Point as Position
from shapely.ops import polygonize

from backend.domain.cad import Bounds
from backend.domain.room import UNITS_MM, Opening, Point, RoomResult, RoomScope, RoomShape, Wall
from backend.domain.room_walls import WallTolerance, prepare_walls


class RoomError(ValueError):
    """以稳定英文代码表示需要用户修正的房间输入。"""


@dataclass(frozen=True)
class Symbol:
    """模型空间内一个门窗符号的范围及来源。"""

    kind: Literal["door", "window"]
    bounds: Bounds
    source: str


@dataclass
class Evidence:
    """分析使用的只读证据，不包含 CAD 引擎或文件句柄。"""

    walls: list[Wall] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    labels: list[tuple[str, Point, str]] = field(default_factory=list)
    reference_length: float | None = None
    curved: bool = False


def scale_for(scope: RoomScope, evidence: Evidence) -> float | None:
    """按已知直线长度重新计算毫米换算系数，拒绝无效引用。"""
    if not scope.calibration:
        return UNITS_MM.get(scope.unit)
    if not evidence.reference_length:
        raise RoomError("ROOM_CALIBRATION")
    ratio = scope.calibration.length_mm / evidence.reference_length
    if not 1e-9 <= ratio <= 1e9:
        raise RoomError("ROOM_CALIBRATION")
    return ratio


def candidate(scope: RoomScope, evidence: Evidence, tolerance: WallTolerance, notices: list[str]) -> RoomShape:
    """按选区中心定位闭合面，避免闭合墙体外框覆盖内部房间。"""
    region = box(*scope.selection.min, *scope.selection.max)
    lines, repaired = prepare_walls(evidence.walls, [symbol.bounds for symbol in evidence.symbols], tolerance)
    if repaired:
        notices.append("WALL_GAP_CLOSED")
    # 切分交点后构面，精度网格只作用于副本。拒绝带内环的墙带、越界面和过于复杂的轮廓。
    center = region.centroid
    faces = []
    if lines:
        network = unary_union(lines, grid_size=tolerance.grid)
        if len(network.geoms if hasattr(network, "geoms") else [network]) > 6000:
            raise RoomError("ROOM_TOO_DENSE")
        for face in polygonize(network):
            if not face.interiors and face.covers(center) and region.buffer(tolerance.distance).covers(face):
                faces.append(face)
    if not faces:
        notices.append("OPEN_BOUNDARY")
        return RoomShape()
    polygon = min(faces, key=lambda face: face.area).simplify(0)
    points = list(polygon.exterior.coords)[:-1]
    if len(points) > 128:
        notices.append("COMPLEX_BOUNDARY")
        return RoomShape()
    labels = [(center.distance(Position(point)), text) for text, point, _ in evidence.labels if polygon.covers(Position(point))]
    if len(labels) > 1:
        notices.append("MULTIPLE_NAMES")
    name = min(labels)[1] if labels else ""
    if not name:
        notices.append("NO_NAME")
    return RoomShape(name=name, boundary=points)


def project_symbol(a: Point, b: Point, symbol: Symbol, tolerance: float) -> tuple[float, float] | None:
    """把水平或垂直墙边上的门窗范围投影到有向边，过滤垂直门扇和跨角符号。"""
    axis = 0 if abs(b[0] - a[0]) >= abs(b[1] - a[1]) else 1
    other = 1 - axis
    lo, hi = symbol.bounds.min, symbol.bounds.max
    if abs(a[other] - b[other]) > tolerance or not lo[other] - tolerance <= a[other] <= hi[other] + tolerance:
        return None
    if hi[axis] - lo[axis] <= tolerance or hi[axis] - lo[axis] + tolerance < hi[other] - lo[other]:
        return None
    length = b[axis] - a[axis]
    start, end = sorted(((lo[axis] - a[axis]) / length, (hi[axis] - a[axis]) / length))
    if start * abs(length) < -tolerance or (end - 1) * abs(length) > tolerance:
        return None
    return max(0.0, start), min(1.0, end)


def annotate(shape: RoomShape, evidence: Evidence, tolerance: float, automatic: bool, notices: list[str]):
    """重新关联来源，按墙边合并重复符号，人工洞口只引用与它实际重叠的同类证据。"""
    points = shape.boundary
    edges = []
    matches = []
    for index, (a, b) in enumerate(zip(points, points[1:] + points[:1])):
        line = LineString([a, b])
        # 同一多段线可能对应多条边，只有与边共线且重叠的墙段才作为证据。
        sources = set()
        for wall in evidence.walls:
            if all(abs((x - a[0]) * (b[1] - a[1]) - (y - a[1]) * (b[0] - a[0])) <= tolerance * line.length for x, y in (wall.start, wall.end)):
                u, v = sorted(line.project(Position(point)) for point in (wall.start, wall.end))
                if v > u:
                    sources.add(wall.source)
        edges.append(sorted(sources))
        for symbol in evidence.symbols:
            interval = project_symbol(a, b, symbol, tolerance)
            if interval:
                matches.append((index, symbol, *interval))
    if automatic:
        # 同一位置可能含多条窗框线，优先取完整跨度，防止重复生成洞口。
        for edge, symbol, start, end in sorted(matches, key=lambda item: item[2] - item[3]):
            if len(shape.openings) == 64:
                notices.append("OPENING_LIMIT")
                break
            if not any(o.edge == edge and o.start < end and start < o.end for o in shape.openings):
                shape.openings.append(Opening(kind=symbol.kind, edge=edge, start=start, end=end))
    refs = [
        sorted({s.source for edge, s, start, end in matches if edge == o.edge and s.kind == o.kind and start < o.end and o.start < end})
        for o in shape.openings
    ]
    name_source = None
    if shape.name and points:
        polygon = Polygon(points)
        name_source = next((key for name, point, key in evidence.labels if name == shape.name and polygon.covers(Position(point))), None)
    return edges, refs, name_source


def validate_shape(scope: RoomScope, shape: RoomShape, tolerance: float) -> Polygon:
    """拒绝自交、退化、越界轮廓以及越过墙角或相互重叠的洞口。"""
    points = shape.boundary
    if len(points) < 3 or len(set(points)) != len(points):
        raise RoomError("ROOM_BOUNDARY")
    polygon = Polygon(points)
    if not polygon.is_valid or polygon.area <= 0 or not box(*scope.selection.min, *scope.selection.max).buffer(tolerance).covers(polygon):
        raise RoomError("ROOM_BOUNDARY")
    for i, item in enumerate(shape.openings):
        if item.edge >= len(points) or item.start >= item.end:
            raise RoomError("ROOM_OPENING")
        if any(other.edge == item.edge and other.start < item.end and item.start < other.end for other in shape.openings[:i]):
            raise RoomError("ROOM_OPENING")
    return polygon


def analyze(scope: RoomScope, evidence: Evidence, corrected: RoomShape | None = None) -> RoomResult:
    """计算候选或验证校正稿，面积与正逆变换由服务端从同一比例生成。"""
    scale = scale_for(scope, evidence)
    tolerance = WallTolerance.for_scope(scope, scale)
    notices = []
    if evidence.curved:
        notices.append("CURVED_WALL")
    if not scale:
        notices.append("UNKNOWN_UNIT")
    if corrected is not None:
        if not scale:
            raise RoomError("ROOM_UNIT")
        if not corrected.name.strip():
            raise RoomError("ROOM_NAME")
        polygon = validate_shape(scope, corrected, tolerance.distance)
        shape = corrected.model_copy(update={"name": corrected.name.strip()})
    else:
        shape = candidate(scope, evidence, tolerance, notices)
        polygon = Polygon(shape.boundary) if shape.boundary else None
    edges, refs, label = annotate(shape, evidence, tolerance.distance, corrected is None, notices)
    area = polygon.area * scale**2 if polygon and scale else None
    if area is not None and not isfinite(area):
        raise RoomError("ROOM_BOUNDARY")
    x, y = scope.selection.min
    return RoomResult(
        scope=scope,
        shape=shape,
        walls=evidence.walls,
        area_mm2=area,
        notices=notices,
        rules_version="room-2",
        edge_sources=edges,
        opening_sources=refs,
        name_source=label,
        to_mm=(scale, -x * scale, -y * scale) if scale else None,
        to_source=(1 / scale, x, y) if scale else None,
    )
