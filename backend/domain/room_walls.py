"""在分析副本上规范直墙、合并共线区间并处理有证据的洞口。"""

from collections import defaultdict
from dataclasses import dataclass, field
from math import floor

from shapely import LineString

from backend.domain.cad import Bounds
from backend.domain.room import BoundaryIssue, RoomScope, Wall
from backend.domain.room_frames import frame_symbols, opposite_opening
from backend.domain.room_openings import Symbol, resolve_gap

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


@dataclass
class WallNetwork:
    """记录本次构面的分析线、已验证洞口及待定位的异常，原始证据保持不变。"""

    lines: list[LineString] = field(default_factory=list)
    repaired: bool = False
    symbols: list[Symbol] = field(default_factory=list)
    gaps: list[BoundaryIssue] = field(default_factory=list)
    checks: list[BoundaryIssue] = field(default_factory=list)


def span(axis: int, level: float, left: float, right: float) -> Bounds:
    """把沿墙区间转换为源图中的水平或垂直线段。"""
    if axis == 0:
        return Bounds(min=(left, level), max=(right, level))
    return Bounds(min=(level, left), max=(level, right))


def align_junctions(groups, walls: list[Wall], tolerance: WallTolerance, network: WallNetwork) -> None:
    """仅向外延伸至唯一的垂直墙段内部，最多十个数值网格，不连接偏移墙角。"""
    if not tolerance.gap:
        return
    # 先查原始交点再统一应用，避免用第一次补线作为另一次补线的证据。
    changes = []
    for (axis, key), intervals in groups.items():
        level = key * tolerance.grid
        for i, (left, right, index) in enumerate(intervals):
            for direction, endpoint in ((-1, left), (1, right)):
                targets = {}
                cell = tolerance.cell(endpoint)
                for step in range(11):
                    target = cell + direction * step
                    for a, b, other in groups.get((1 - axis, target), ()):
                        if a < level < b:
                            targets[target] = other
                if len(targets) != 1 or cell in targets:
                    continue
                target, other = next(iter(targets.items()))
                # 用原始交点距离判定上限，不能让量化舍入放宽允差。
                wall = walls[other]
                a, b = wall.start, wall.end
                ratio = (level - a[1 - axis]) / (b[1 - axis] - a[1 - axis])
                crossing = a[axis] + ratio * (b[axis] - a[axis])
                value = target * tolerance.grid
                if not 0 < (crossing - endpoint) * direction <= 10 * tolerance.grid:
                    continue
                changes.append((intervals, i, direction, value))
                bounds = span(axis, level, *sorted((endpoint, value)))
                network.checks.append(
                    BoundaryIssue(
                        code="JUNCTION",
                        bounds=bounds,
                        sources=[walls[index].source, walls[other].source],
                        width_mm=abs(crossing - endpoint) / tolerance.distance,
                    )
                )
    for intervals, i, direction, value in changes:
        left, right, index = intervals[i]
        intervals[i] = (value, right, index) if direction < 0 else (left, value, index)


def prepare_walls(walls: list[Wall], symbols: list[Symbol], tolerance: WallTolerance) -> WallNetwork:
    """合并水平和垂直的连续区间，保留斜墙交给构面引擎；原始墙线供来源追溯。"""
    groups = defaultdict(list)
    segments = []
    network = WallNetwork()
    frames = frame_symbols(symbols, tolerance.distance) if tolerance.gap else []
    unresolved = []
    symbols = [*symbols, *frames]
    used = set()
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

    align_junctions(groups, walls, tolerance, network)
    for (axis, key), intervals in groups.items():
        level = key * tolerance.grid
        intervals.sort()
        start, end, first = intervals[0]
        last = first
        merged = []
        for left, right, index in intervals[1:]:
            gap = left - end
            if gap > 0 and tolerance.cell(left) != tolerance.cell(end):
                if gap <= tolerance.gap:
                    network.repaired = True
                    network.checks.append(
                        BoundaryIssue(
                            code="SEAM",
                            bounds=span(axis, level, end, left),
                            sources=list(dict.fromkeys([walls[last].source, walls[index].source])),
                            width_mm=gap / tolerance.distance,
                        )
                    )
                else:
                    bounds = span(axis, level, end, left)
                    opening, related = resolve_gap(bounds, axis, symbols, tolerance.distance, bool(tolerance.gap))
                    width = gap / tolerance.distance if tolerance.gap else None
                    if not opening:
                        code = "CONFLICT" if related else "GAP"
                        sources = list(dict.fromkeys([walls[last].source, walls[index].source, *related]))
                        network.gaps.append(BoundaryIssue(code=code, bounds=bounds, sources=sources[:16], width_mm=width))
                        unresolved.append((network.gaps[-1], related))
                        merged.append((start, end, first))
                        start, end, first = left, right, index
                        last = index
                        continue
                    if opening.proof:
                        network.checks.append(BoundaryIssue(code=opening.proof, bounds=bounds, sources=list(opening.sources[:16]), width_mm=width))
                    used.update(opening.sources)
                    network.symbols.append(opening)
            if right > end:
                last = index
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
    network.lines = [line for _, line in segments]
    if tolerance.gap:
        # 只从已确证的开启弧和完整门框向对面投影，补线不得参与下一轮推断。
        verified = [s for s in network.symbols if s.proof in {"SWING", "FRAME"}]
        pending = []
        for issue, related in unresolved:
            match = opposite_opening(issue, verified, walls, tolerance.distance)
            if not match:
                pending.append(issue)
                continue
            opening, check = match
            # 若对侧还存在独立的其他门窗符号，交给人工确认。
            if set(related).difference(opening.sources):
                pending.append(issue)
                continue
            network.lines.append(LineString([issue.bounds.min, issue.bounds.max]))
            network.checks.append(check)
            network.symbols.append(opening)
        network.gaps = pending
    # 原图已有连续墙边的普通门窗仍允许标注。未能对齐缺口的几何假设绝不直接生成洞口。
    network.symbols.extend(symbol for symbol in symbols if not symbol.hinge and symbol.primitive != "FRAME" and symbol.source not in used)
    return network
