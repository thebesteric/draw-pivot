"""在分析副本上规范直墙、合并共线区间并处理有证据的洞口。"""

from collections import defaultdict
from dataclasses import dataclass
from math import floor

from shapely import LineString

from backend.domain.cad import Bounds
from backend.domain.room import RoomScope, Wall

MAX_GAP_MM = 1.0


@dataclass(frozen=True, slots=True)
class WallTolerance:
    """区分几何运算精度和可修复的物理缝隙，所有值均为源图单位。"""

    grid: float
    distance: float
    gap: float

    def cell(self, value: float) -> int:
        """与构面网格对齐，避免把浮点尾差当成待修复的物理缝隙。"""
        return floor(value / self.grid + 0.5)

    @classmethod
    def for_scope(cls, scope: RoomScope, scale: float | None) -> "WallTolerance":
        """标定后以千分之一毫米构面，未知比例时仅容许相对浮点误差。"""
        if scale is None:
            epsilon = max(b - a for a, b in zip(scope.selection.min, scope.selection.max)) * 1e-9
            return cls(epsilon, epsilon, 0)
        return cls(0.001 / scale, 1 / scale, MAX_GAP_MM / scale)


def matches_opening(axis: int, level: float, start: float, end: float, symbols: list[Bounds], distance: float) -> bool:
    """符号需穿过墙线、对齐缺口两端且沿墙跨度足够，防止把垂直门扇当洞口。"""
    other = 1 - axis
    for bounds in symbols:
        lo, hi = bounds.min, bounds.max
        if not lo[other] - distance <= level <= hi[other] + distance:
            continue
        if hi[axis] - lo[axis] <= distance or hi[axis] - lo[axis] + distance < hi[other] - lo[other]:
            continue
        if abs(lo[axis] - start) <= distance and abs(hi[axis] - end) <= distance:
            return True
    return False


def prepare_walls(walls: list[Wall], symbols: list[Bounds], tolerance: WallTolerance) -> tuple[list[LineString], bool]:
    """合并水平和垂直的连续区间，保留斜墙交给构面引擎；原始墙线供来源追溯。"""
    groups = defaultdict(list)
    segments = []
    repaired = False
    for index, wall in enumerate(walls):
        a, b = wall.start, wall.end
        if a == b:
            continue
        axis = 0 if abs(a[0] - b[0]) >= abs(a[1] - b[1]) else 1
        other = 1 - axis
        # 只按数值精度归并同轴线，不以补缝距离吸附不同墙面。
        level = tolerance.cell(a[other])
        if level != tolerance.cell(b[other]):
            segments.append((index, LineString([a, b])))
            continue
        left, right = sorted((a[axis], b[axis]))
        groups[axis, level].append((left, right, index))

    for (axis, key), intervals in groups.items():
        level = key * tolerance.grid
        intervals.sort()
        start, end, first = intervals[0]
        merged = []
        for left, right, index in intervals[1:]:
            gap = left - end
            if gap > 0 and tolerance.cell(left) != tolerance.cell(end):
                if gap <= tolerance.gap:
                    repaired = True
                elif not matches_opening(axis, level, end, left, symbols, tolerance.distance):
                    merged.append((start, end, first))
                    start, end, first = left, right, index
                    continue
            end = max(end, right)
            first = min(first, index)
        merged.append((start, end, first))
        # 保持首条来源的方向和顺序，避免索引遍历顺序改变顶点编号与洞口方向。
        for left, right, index in merged:
            if walls[index].start[axis] > walls[index].end[axis]:
                left, right = right, left
            points = [(left, level), (right, level)] if axis == 0 else [(level, left), (level, right)]
            segments.append((index, LineString(points)))
    segments.sort(key=lambda item: item[0])
    return [line for _, line in segments], repaired
