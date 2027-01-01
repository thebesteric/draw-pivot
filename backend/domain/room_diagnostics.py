"""从已切分的墙网提取与当前房间有关的可定位复核项。"""

from collections import Counter
from math import dist, floor

from shapely import Geometry, LineString, Point, Polygon, get_parts

from backend.domain.cad import Bounds
from backend.domain.room import BoundaryIssue, Wall
from backend.domain.room_walls import WallNetwork


def locate(code: str, geometry: Geometry, walls: list[Wall], grid: float) -> BoundaryIssue:
    """只关联位置重合的原始线段，内环和隔墙要求有实际重叠长度。"""
    x, y, u, v = geometry.bounds
    region = geometry.buffer(2 * grid)
    sources = set()
    for wall in walls:
        line = LineString([wall.start, wall.end])
        if region.intersects(line) and (code == "ENDPOINT" or region.intersection(line).length > 8 * grid):
            sources.add(wall.source)
    return BoundaryIssue(code=code, bounds=Bounds(min=(x, y), max=(u, v)), sources=sorted(sources)[:16])


def open_issues(
    network: Geometry, center: Point, prepared: WallNetwork, walls: list[Wall], grid: float, scale: float | None = None
) -> list[BoundaryIssue]:
    """优先定位点击点附近的共线断口，排除两端都已接入其他墙线的普通间隔。"""
    counts = Counter(point for line in get_parts(network) for point in (line.coords[0], line.coords[-1]))
    free = {p for p, degree in counts.items() if degree == 1}
    # 网格化后直接查找端点，避免缺口数与悬空端点数相乘。
    cells = {(round(x / grid), round(y / grid)) for x, y in free}
    # 搜索框可能扩大到相邻平面。只提示附近端点，避免把两栋平面之间的留白当作门洞。
    radius = 8000 / scale if scale else float("inf")
    origin = center.coords[0]
    gaps = []
    for issue in prepared.gaps:
        ends = (issue.bounds.min, issue.bounds.max)
        if issue.width_mm is not None and issue.width_mm > 6000:
            continue
        if any(dist(origin, (x, y)) <= radius and (floor(x / grid + 0.5), floor(y / grid + 0.5)) in cells for x, y in ends):
            gaps.append(issue)
    if gaps:
        return sorted(gaps, key=lambda item: center.distance(LineString([item.bounds.min, item.bounds.max])))[:8]
    closest = sorted((p for p in free if dist(origin, p) <= radius), key=lambda p: (dist(origin, p), p))[:8]
    return [locate("ENDPOINT", Point(p), walls, grid) for p in closest]


def interior_issues(face: Polygon, network: Geometry, walls: list[Wall], distance: float, grid: float) -> list[BoundaryIssue]:
    """闭环与悬空隔墙都需复核，绝不擅自扣除面积或忽略内部墙线。"""
    if face.interiors:
        return [locate("INNER_RING", ring, walls, grid) for ring in list(face.interiors)[:8]]
    inside = network.intersection(face.buffer(-distance))
    return [locate("PARTITION", inside, walls, grid)] if not inside.is_empty else []


def boundary_checks(face: Polygon, prepared: WallNetwork, grid: float) -> list[BoundaryIssue]:
    """只显示落在本房间外轮廓上的接头和门扇，避免混入相邻房间。"""
    border = face.exterior.buffer(2 * grid)
    return [issue for issue in prepared.checks if border.covers(LineString([issue.bounds.min, issue.bounds.max]))][:8]
