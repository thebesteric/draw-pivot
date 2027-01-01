"""按同一块内的门框、开启弧与两端墙垛确认洞口，拒绝跨块拼凑。"""

from collections import defaultdict
from dataclasses import replace

from backend.domain.cad import Bounds
from backend.domain.room import BoundaryIssue, Wall
from backend.domain.room_openings import Symbol


def frame_symbols(symbols: list[Symbol], unit: float) -> list[Symbol]:
    """只接纳同层同块的成对边框和连续开启弧，使用整块实际尺寸而非猜测缺口宽度。"""
    blocks = defaultdict(list)
    for symbol in symbols:
        parent = symbol.source.rpartition("/")[0]
        if parent and not symbol.hinge and symbol.primitive in {"ARC", "LINE"}:
            blocks[parent, symbol.layer, symbol.kind].append(symbol)
    frames = []
    for parts in blocks.values():
        arcs = [s for s in parts if s.primitive == "ARC"]
        if len(arcs) not in (1, 2):
            continue
        for axis in (0, 1):
            frame = match_frame(parts, arcs, axis, unit)
            if frame:
                frames.append(frame)
    return frames


def match_frame(parts: list[Symbol], arcs: list[Symbol], axis: int, unit: float) -> Symbol | None:
    """沿跨度核对弧段接点和叶片深度，至少有两条边线落在框的外端。"""
    other = 1 - axis
    start = min(s.bounds.min[axis] for s in parts)
    end = max(s.bounds.max[axis] for s in parts)
    width = end - start
    if not 450 * unit <= width <= 3200 * unit:
        return None
    ordered = sorted(arcs, key=lambda s: s.bounds.min[axis])
    if len(arcs) == 2 and abs(ordered[0].bounds.max[axis] - ordered[1].bounds.min[axis]) > unit:
        return None
    if ordered[-1].bounds.max[axis] - ordered[0].bounds.min[axis] < width * 0.8:
        return None
    # 端框必须与弧的开启深度对应，不能只凭图块外包框补全。
    sides = []
    for arc in ordered:
        lo, hi = arc.bounds.min, arc.bounds.max
        span = hi[axis] - lo[axis]
        depth = hi[other] - lo[other]
        if not 350 * unit <= span <= 1600 * unit or not 0.9 * span <= depth <= 1.1 * span:
            return None
    for edge, arc in ((start, ordered[0]), (end, ordered[-1])):
        candidates = [
            s
            for s in parts
            if s.primitive == "LINE"
            and max(abs(s.bounds.min[axis] - edge), abs(s.bounds.max[axis] - edge)) <= unit
            and abs(s.bounds.min[other] - arc.bounds.min[other]) <= unit
            and abs(s.bounds.max[other] - arc.bounds.max[other]) <= unit
        ]
        if not candidates:
            return None
        sides.append(candidates[0])
    low = max(s.bounds.min[other] for s in sides)
    high = min(s.bounds.max[other] for s in sides)
    if high - low < 350 * unit:
        return None
    bounds = Bounds(min=(start, low), max=(end, high)) if not axis else Bounds(min=(low, start), max=(high, end))
    keys = sorted(s.source for s in parts)
    return Symbol(parts[0].kind, bounds, keys[0], tuple(keys[1:]), layer=parts[0].layer, primitive="FRAME", frame_axis=axis)


def opposite_opening(gap: BoundaryIssue, openings: list[Symbol], walls: list[Wall], unit: float) -> tuple[Symbol, BoundaryIssue] | None:
    """仅当洞口内外跨度相同且有两条完整、独立的侧壁时，把门洞关联到另一侧墙面。"""
    a, b = gap.bounds.min, gap.bounds.max
    axis = int(a[0] == b[0])
    other = 1 - axis
    candidates = []
    for opening in openings:
        lo, hi = opening.bounds.min, opening.bounds.max
        if abs(lo[axis] - a[axis]) > unit or abs(hi[axis] - b[axis]) > unit or lo[other] != hi[other]:
            continue
        thickness = abs(lo[other] - a[other])
        if not 50 * unit <= thickness <= 400 * unit:
            continue
        # 只检查原有墙段的两个端点，不能跨越未画出的墙厚或借延长线证明自身。
        start, end = sorted((a[other], lo[other]))
        jambs = []
        for offset in (a[axis], b[axis]):
            match = next(
                (
                    w
                    for w in walls
                    if max(abs(w.start[axis] - offset), abs(w.end[axis] - offset)) <= unit
                    and abs(min(w.start[other], w.end[other]) - start) <= unit
                    and abs(max(w.start[other], w.end[other]) - end) <= unit
                ),
                None,
            )
            if match:
                jambs.append(match.source)
        if len(jambs) == 2:
            sources = list(dict.fromkeys([*jambs, *opening.sources]))[:16]
            issue = BoundaryIssue(code="REVEAL", bounds=gap.bounds, sources=sources, width_mm=gap.width_mm)
            candidates.append((replace(opening, bounds=gap.bounds), issue))
    return candidates[0] if len(candidates) == 1 else None
