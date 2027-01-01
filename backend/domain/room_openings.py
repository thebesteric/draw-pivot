"""把墙上缺口与门窗图元对齐，独立保留假设、采用的跨度和原始证据。"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from backend.domain.cad import Bounds
from backend.domain.room import Point


@dataclass(frozen=True, slots=True)
class Symbol:
    """单个门窗符号或已核实的组合洞口，铰点仅用于无语义图层的门扇假设。"""

    kind: Literal["door", "window"]
    bounds: Bounds
    source: str
    parts: tuple[str, ...] = ()
    hinge: Point | None = None
    layer: str = ""
    primitive: str = ""
    frame_axis: int | None = None
    proof: Literal["FRAME", "SWING", "GLAZING"] | None = None

    @property
    def sources(self) -> tuple[str, ...]:
        """返回构成同一洞口的全部实例路径。"""
        return (self.source, *self.parts)


def on_wall(symbol: Symbol, axis: int, level: float, distance: float) -> bool:
    """过滤垂直门扇，无图层语义的弧线还需铰点落在墙上且半径符合单扇尺度。"""
    other = 1 - axis
    lo, hi = symbol.bounds.min, symbol.bounds.max
    span = hi[axis] - lo[axis]
    if span <= distance or span + distance < hi[other] - lo[other]:
        return False
    if symbol.hinge:
        return abs(symbol.hinge[other] - level) <= distance and 450 * distance <= span <= 1600 * distance
    return lo[other] - distance <= level <= hi[other] + distance


def resolve_gap(gap: Bounds, axis: int, symbols: list[Symbol], distance: float, calibrated: bool) -> tuple[Symbol | None, list[str]]:
    """只拼接同一块内连续的同类符号或外侧铰接的双扇门，类型冲突时保留缺口。"""
    other = 1 - axis
    start, end, level = gap.min[axis], gap.max[axis], gap.min[other]
    groups = defaultdict(list)
    related = set()
    kinds = set()
    matched = set()
    proof = None
    for symbol in symbols:
        if symbol.frame_axis is not None and symbol.frame_axis != axis:
            continue
        if symbol.hinge and not calibrated:
            continue
        lo, hi = symbol.bounds.min, symbol.bounds.max
        if hi[axis] <= start + distance or lo[axis] >= end - distance or not lo[other] - distance <= level <= hi[other] + distance:
            continue
        related.update(symbol.sources)
        if not on_wall(symbol, axis, level, distance) or lo[axis] < start - distance or hi[axis] > end + distance:
            continue
        kinds.add(symbol.kind)
        if abs(lo[axis] - start) <= distance and abs(hi[axis] - end) <= distance:
            matched.update(symbol.sources)
            if symbol.primitive == "FRAME":
                proof = "FRAME"
            elif symbol.hinge:
                proof = "SWING"
            continue
        parent = symbol.source.rpartition("/")[0]
        if symbol.hinge:
            # 两个铰点必须位于洞口外端，且两扇向同一侧开启。
            if min(abs(symbol.hinge[axis] - p) for p in (start, end)) > distance:
                continue
            groups[parent, symbol.layer, hi[other] - level > distance].append(symbol)
        elif parent:
            groups[parent, symbol.layer, None].append(symbol)

    if len(kinds) != 1:
        return None, sorted(related)
    for (_, _, swing), group in groups.items():
        if len(group) < 2 or (swing is not None and len(group) != 2):
            continue
        # 重叠或重复的同块窗框可组成连续投影，门扇则仍要求首尾准确相接。
        cursor = start
        rail = all(s.kind == "window" and s.primitive == "LINE" and s.bounds.max[other] - s.bounds.min[other] <= distance for s in group)
        for symbol in sorted(group, key=lambda part: part.bounds.min[axis]):
            delta = symbol.bounds.min[axis] - cursor
            if delta > distance or (delta < -distance and not rail):
                break
            cursor = max(cursor, symbol.bounds.max[axis])
        else:
            if abs(cursor - end) <= distance:
                matched.update(source for part in group for source in part.sources)
                if swing is not None:
                    proof = "SWING"
                elif rail and not proof:
                    proof = "GLAZING"
    if not matched:
        return None, sorted(related)
    source, *parts = sorted(matched)
    return Symbol(kinds.pop(), gap, source, tuple(parts), proof=proof), sorted(related)
