"""在源图分析副本上构造单房间，保留墙线、洞口和房名的证据。"""

from dataclasses import dataclass, field, replace
from itertools import pairwise
from math import isfinite

from shapely import Geometry, LineString, Polygon, box, unary_union
from shapely import Point as Position
from shapely.ops import polygonize

from backend.domain.cad import Bounds
from backend.domain.room import UNITS_MM, BoundaryIssue, DrawingBasis, Opening, Point, RoomResult, RoomScope, RoomShape, Wall
from backend.domain.room_columns import Column
from backend.domain.room_diagnostics import boundary_checks, interior_issues, open_issues
from backend.domain.room_evidence import review_targets
from backend.domain.room_openings import Symbol
from backend.domain.room_screening import ShaftOutline, screen_face
from backend.domain.room_walls import WallNetwork, WallTolerance, prepare_walls

MAX_WALLS = 800


class RoomError(ValueError):
    """以稳定英文代码表示需要用户修正的房间输入。"""


@dataclass
class Evidence:
    """分析使用的只读证据，不包含 CAD 引擎或文件句柄。"""

    walls: list[Wall] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    labels: list[tuple[str, Point, str]] = field(default_factory=list)
    reference_length: float | None = None
    curved: bool = False
    columns: list[Column] = field(default_factory=list)
    shafts: list[ShaftOutline] = field(default_factory=list)

    def connected(self, scale: float | None, excluded: list[str]) -> "Evidence":
        """仅在当前分析副本中接入可验证的柱边，保持缓存与被排除的墙体独立。"""
        if not scale or not self.columns:
            return self
        ignored = set(excluded)
        eligible = [w for w in self.walls if w.source not in ignored]
        walls = self.walls.copy()
        for column in self.columns:
            walls.extend(column.connected_edges(eligible, scale))
            if len(walls) > MAX_WALLS:
                raise RoomError("ROOM_TOO_DENSE")
        return replace(self, walls=walls)


def scale_for(scope: DrawingBasis, evidence: Evidence) -> float | None:
    """按已知直线长度重新计算毫米换算系数，拒绝无效引用。"""
    if not scope.calibration:
        return UNITS_MM.get(scope.unit)
    if not evidence.reference_length:
        raise RoomError("ROOM_CALIBRATION")
    ratio = scope.calibration.length_mm / evidence.reference_length
    if not 1e-9 <= ratio <= 1e9:
        raise RoomError("ROOM_CALIBRATION")
    return ratio


def point_rejection(face: Polygon, network: Geometry, scale: float) -> str | None:
    """点选只返回可独立审阅的房间，尺度阈值仅作候选筛查，不限制人工描边。"""
    if face.interiors:
        return "POINT_CONFLICT"
    if face.area * scale**2 > 250_000_000:
        return "POINT_TOO_LARGE"
    # 悬空隔墙不会参与 polygonize，若内部仍有墙段，外框可能跨越多个未闭合的房间。
    if network.intersects(face.buffer(-1 / scale)):
        return "POINT_CONFLICT"
    return None


def wall_geometry(prepared: WallNetwork, tolerance: WallTolerance) -> Geometry:
    """单间和批量共用交点切分精度与构面资源上限。"""
    network = unary_union(prepared.lines, grid_size=tolerance.grid)
    if len(network.geoms if hasattr(network, "geoms") else [network]) > 6000:
        raise RoomError("ROOM_TOO_DENSE")
    return network


def label_conflicts(face: Polygon, evidence: Evidence) -> list[BoundaryIssue]:
    """边界闭合后仍要保留多处房名原文，即使内部隔墙异常已经触发拒绝。"""
    labels = {(text, point): source for text, point, source in evidence.labels if face.covers(Position(point))}
    if len(labels) < 2:
        return []
    return [
        BoundaryIssue(code="LABELS", bounds=Bounds(min=p, max=p), sources=[key], width_mm=None, label=text)
        for (text, p), key in list(labels.items())[:8]
    ]


def containing_faces(network: Geometry, region: Polygon, center: Position, tolerance: WallTolerance) -> list[Polygon]:
    """识别与排除试算共用同一定位点及覆盖约束，不能把搜索框当作外墙。"""
    window = region.buffer(tolerance.distance)
    return [face for face in polygonize(network) if face.covers(center) and window.covers(face)]


def candidate(
    scope: RoomScope,
    evidence: Evidence,
    tolerance: WallTolerance,
    notices: list[str],
    scale: float | None,
    prepared: WallNetwork,
    issues: list[BoundaryIssue],
) -> RoomShape:
    """按明确点击点或框选中心定位闭合面，搜索框只筛选证据，不参与构面。"""
    region = box(*scope.selection.min, *scope.selection.max)
    lines = prepared.lines
    if prepared.repaired:
        notices.append("WALL_GAP_CLOSED")
    # 切分交点后构面，精度网格只作用于副本。拒绝带内环的墙带、越界面和过于复杂的轮廓。
    center = Position(scope.seed) if scope.seed else region.centroid
    if not lines:
        notices.append("OPEN_BOUNDARY")
        return RoomShape()
    network = wall_geometry(prepared, tolerance)
    # 在共享墙或有依据的门窗补线附近点击时，两侧房间均不可自动选取。
    if scope.seed and network.distance(center) <= tolerance.distance:
        notices.append("POINT_ON_WALL")
        return RoomShape()
    faces = containing_faces(network, region, center, tolerance)
    if not faces:
        issues.extend(open_issues(network, center, prepared, evidence.walls, tolerance.grid, scale))
        notices.append("OPEN_BOUNDARY")
        return RoomShape()
    face = min(faces, key=lambda face: face.area)
    if scope.seed:
        if not scale:
            raise RoomError("ROOM_UNIT")
        reason = "POINT_CONFLICT" if len(faces) != 1 else point_rejection(faces[0], network, scale)
        if reason:
            if reason == "POINT_CONFLICT":
                issues.extend(interior_issues(face, network, evidence.walls, tolerance.distance, tolerance.grid))
                issues.extend(label_conflicts(face, evidence))
                issues.extend(boundary_checks(face, prepared, tolerance.grid))
            notices.append(reason)
            return RoomShape()
    elif face.interiors or network.intersects(face.buffer(-tolerance.distance)):
        issues.extend(interior_issues(face, network, evidence.walls, tolerance.distance, tolerance.grid))
        issues.extend(label_conflicts(face, evidence))
        issues.extend(boundary_checks(face, prepared, tolerance.grid))
        notices.append("BOUNDARY_CONFLICT")
        return RoomShape()
    polygon = face.simplify(0)
    points = list(polygon.exterior.coords)[:-1]
    if len(points) > 128:
        notices.append("COMPLEX_BOUNDARY")
        return RoomShape()
    # 先保留内环和分隔冲突，只有唯一完整面才能判断其内部是否有柱体或井道证据。
    if scale:
        checks = screen_face(polygon, evidence, scale, tolerance, has_door(polygon, prepared, tolerance), scope.seed is not None)
        if checks:
            issues.extend(checks)
            reason = {"COLUMN_OVERLAP": "POINT_COLUMN", "SHAFT": "POINT_SHAFT", "WALL_BAND": "POINT_WALL_BAND", "SMALL_SPACE": "POINT_TOO_SMALL"}
            notices.append(reason[checks[0].code] if scope.seed else "STRUCTURE_CONFLICT")
            return RoomShape()
    labels = [(text, point) for text, point, _ in evidence.labels if polygon.covers(Position(point))]
    if len(labels) > 1:
        # 同名房间也可能分属两间，只有同一位置的重复文字可以视为一处。
        if scope.seed and len(set(labels)) > 1:
            issues.extend(label_conflicts(polygon, evidence))
            notices.append("POINT_CONFLICT")
            return RoomShape()
        notices.append("MULTIPLE_NAMES")
    name = min((center.distance(Position(point)), text) for text, point in labels)[1] if labels else ""
    if not name:
        notices.append("NO_NAME")
    issues.extend(boundary_checks(face, prepared, tolerance.grid))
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


def has_door(face: Polygon, prepared: WallNetwork, tolerance: WallTolerance) -> bool:
    """仅接受能投影到实际外轮廓上的门洞，不能用附近的门扇或窗线提升小面。"""
    doors = [symbol for symbol in prepared.symbols if symbol.kind == "door"]
    return bool(doors) and any(project_symbol(a, b, door, tolerance.distance) for a, b in pairwise(face.exterior.coords) for door in doors)


def annotate(shape: RoomShape, evidence: Evidence, symbols: list[Symbol], tolerance: float, automatic: bool, notices: list[str]):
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
        for symbol in symbols:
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
        sorted(
            {key for edge, s, start, end in matches if edge == o.edge and s.kind == o.kind and start < o.end and o.start < end for key in s.sources}
        )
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


def matching_sources(scope: RoomScope, evidence: Evidence, requested: set[str]) -> set[str]:
    """按选区内真实墙段验证完整实例路径，排除仅包围盒相交的斜线。"""
    region = box(*scope.selection.min, *scope.selection.max)
    return {w.source for w in evidence.walls if w.source in requested and region.intersects(LineString([w.start, w.end]))}


def filter_walls(scope: RoomScope, evidence: Evidence) -> tuple[Evidence, list[Wall]]:
    """按完整实例路径移出当前选区的直墙，不修改原索引、比例依据或其他房间。"""
    excluded = set(scope.excluded_sources)
    if not excluded:
        return evidence, []
    # 任何未知或范围外来源都拒绝整份清单，避免校正稿在无提示的情况下丢失部分选择。
    if matching_sources(scope, evidence, excluded) != excluded:
        raise RoomError("ROOM_EXCLUSION")
    removed = [wall for wall in evidence.walls if wall.source in excluded]
    remaining = [wall for wall in evidence.walls if wall.source not in excluded]
    return replace(evidence, walls=remaining), removed


def analyze(scope: RoomScope, evidence: Evidence, corrected: RoomShape | None = None) -> RoomResult:
    """计算候选或验证校正稿，面积与正逆变换由服务端从同一比例生成。"""
    # 识别和保存均从未过滤的原始证据重建排除结果，防止客户端注入墙段或误用旧版本。
    scale = scale_for(scope, evidence)
    evidence, excluded_walls = filter_walls(scope, evidence.connected(scale, scope.excluded_sources))
    tolerance = WallTolerance.for_scope(scope, scale)
    notices = []
    issues = []
    # 校正保存也从原始证据重新解析组合洞口，不能信任客户端传来的图元关联。
    prepared = prepare_walls(evidence.walls, evidence.symbols, tolerance)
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
        issues.extend(boundary_checks(polygon, prepared, tolerance.grid))
        shape = corrected.model_copy(update={"name": corrected.name.strip()})
    else:
        shape = candidate(scope, evidence, tolerance, notices, scale, prepared, issues)
        polygon = Polygon(shape.boundary) if shape.boundary else None
    edges, refs, label = annotate(shape, evidence, prepared.symbols, tolerance.distance, corrected is None, notices)
    # 只提示实际参与房间轮廓的柱子，位置与原始实例来源可回到原图核查。
    used = {key for edge in edges for key in edge}
    for column in evidence.columns:
        if column.source in used and not any(issue.code == "COLUMN" and column.source in issue.sources for issue in issues):
            bounds = Bounds(min=tuple(map(min, zip(*column.points))), max=tuple(map(max, zip(*column.points))))
            issues.append(BoundaryIssue(code="COLUMN", bounds=bounds, sources=[column.source], width_mm=None))
    area = polygon.area * scale**2 if polygon and scale else None
    if area is not None and not isfinite(area):
        raise RoomError("ROOM_BOUNDARY")
    x, y = scope.selection.min
    # 单间与批量使用同一组可见疑点，不能为未展示的异常生成复核目标。
    visible_issues = issues[:8]
    targets = review_targets(visible_issues, evidence.walls, {c.source for c in evidence.columns}, scale, tolerance)
    return RoomResult(
        scope=scope,
        shape=shape,
        walls=evidence.walls,
        excluded_walls=excluded_walls,
        area_mm2=area,
        notices=notices,
        issues=visible_issues,
        review_targets=targets,
        rules_version="room-6"
        if any(i.code in {"COLUMN", "FRAME", "REVEAL", "GLAZING"} for i in issues)
        else "room-5"
        if excluded_walls
        else "room-4",
        edge_sources=edges,
        opening_sources=refs,
        name_source=label,
        to_mm=(scale, -x * scale, -y * scale) if scale else None,
        to_source=(1 / scale, x, y) if scale else None,
    )
