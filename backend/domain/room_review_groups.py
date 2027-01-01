"""只在本轮批量扫描内归并可证明重复的复核点，不改变单间判断。"""

from collections import defaultdict
from dataclasses import dataclass
from math import dist

from shapely import LineString, STRtree

from backend.domain.cad import Bounds
from backend.domain.room import Point, RoomResult
from backend.domain.room_plans import PlanResult, distance

OPEN_DISTANCE_MM = 250
MIN_OPEN_IOU = 0.75
INTERIOR_CODES = {"PARTITION", "INNER_RING", "LABELS"}
OPEN_CODES = {"GAP", "ENDPOINT", "CONFLICT"}


@dataclass(frozen=True)
class ReviewPoint:
    """记录原清单下标和空间证据，只有断口需要保留墙段用于隔墙检查。"""

    index: int
    seed: Point
    bounds: Bounds
    barriers: STRtree | None


def nearby_barriers(seed: Point, single: RoomResult, scale: float) -> STRtree:
    """只索引可能穿过近邻连线的墙和断口，避免按点对反复遍历整个搜索窗口。"""
    radius = OPEN_DISTANCE_MM / scale
    x, y = seed
    lines = []
    for wall in single.walls:
        (a, b), (u, v) = wall.start, wall.end
        if min(a, u) <= x + radius and max(a, u) >= x - radius and min(b, v) <= y + radius and max(b, v) >= y - radius:
            lines.append(LineString([wall.start, wall.end]))
    # 同一个断口两侧也可能是不同房间。只在分组时阻止跨越，不据此修补原墙。
    for issue in single.issues:
        if issue.code in {"GAP", "CONFLICT"} and issue.bounds.min != issue.bounds.max:
            lines.append(LineString([issue.bounds.min, issue.bounds.max]))
    return STRtree(lines)


def same_open_area(left: ReviewPoint, right: ReviewPoint, scale: float) -> bool:
    """断口可能被远处多个房间同时搜到，要求定位框高度重合、近邻且之间没有墙。"""
    if dist(left.seed, right.seed) * scale > OPEN_DISTANCE_MM:
        return False
    (x, y), (u, v) = left.bounds.min, left.bounds.max
    (a, b), (c, d) = right.bounds.min, right.bounds.max
    overlap = max(0, min(u, c) - max(x, a)) * max(0, min(v, d) - max(y, b))
    union = (u - x) * (v - y) + (c - a) * (d - b) - overlap
    if not overlap or overlap < MIN_OPEN_IOU * union:
        return False
    path = LineString([left.seed, right.seed])
    return not any(len(p.barriers.query(path, predicate="intersects")) for p in (left, right) if p.barriers)


class ReviewGroups:
    """按完整实例、异常原图位置和房名归集，再用全图平面限制归并范围。"""

    def __init__(self, scale: float) -> None:
        """每轮扫描独立建表，不复用上次的点序号和分区。"""
        self.scale = scale
        self.buckets: dict[tuple, list[ReviewPoint]] = defaultdict(list)

    def add(self, index: int, seed: Point, bounds: Bounds, reason: str | None, name: str, single: RoomResult) -> None:
        """仅接受可定位的内部冲突或断口，普通共墙、门窗和缺失来源不能单独作为依据。"""
        issues = single.issues
        if reason not in {"POINT_CONFLICT", "POINT_SEARCH_LIMIT"} or not issues or any(not i.sources or not all(i.sources) for i in issues):
            return
        closed = reason == "POINT_CONFLICT"
        primary = INTERIOR_CODES if closed else OPEN_CODES
        if not any(i.code in primary for i in issues):
            return
        # 内环、内部隔墙和房名来自命中闭合面内部。要求所有异常位置完全重合，包括退化为点或线的证据，
        # 不能用随种子扩大的搜索窗口代替实际冲突范围，也不能省略块实例前缀。
        evidence = tuple(sorted((i.code, tuple(sorted(i.sources)), i.bounds.min, i.bounds.max, i.label or "") for i in issues))
        key = (reason, name, tuple(sorted(t.source for t in single.review_targets)), evidence)
        barriers = None if closed else nearby_barriers(seed, single, self.scale)
        self.buckets[key].append(ReviewPoint(index, seed, bounds, barriers))

    def repeated(self) -> bool:
        """无重复证据时无需再次提取整图平面。"""
        return any(len(points) > 1 for points in self.buckets.values())

    def resolve(self, plans: PlanResult) -> list[list[int]]:
        """按首次出现顺序输出多点组。分区不完整或定位点归属不唯一时保留单点。"""
        if plans.limited or not plans.regions:
            return []
        result = []
        for points in self.buckets.values():
            if len(points) < 2:
                continue
            by_plan: dict[str, list[list[ReviewPoint]]] = defaultdict(list)
            for point in points:
                matches = [p.key for p in plans.regions if distance(point.seed, p.bounds) == 0]
                if len(matches) != 1:
                    continue
                groups = by_plan[matches[0]]
                # 逐对校验，防止 A 靠近 B、B 靠近 C 时把相隔较远的 A 和 C 串起来。
                for group in groups:
                    if point.barriers is None or all(same_open_area(point, other, self.scale) for other in group):
                        group.append(point)
                        break
                else:
                    groups.append([point])
            result.extend([p.index for p in group] for groups in by_plan.values() for group in groups if len(group) > 1)
        return sorted(result)
