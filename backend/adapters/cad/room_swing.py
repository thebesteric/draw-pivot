"""以门扇的开合几何筛选非标准图层上的门洞证据。"""

from itertools import pairwise
from math import dist

from backend.domain.room_openings import Symbol
from backend.schemas.cad import SvgEntity


def vertices(entity: SvgEntity) -> list[tuple[float, float]]:
    """仅解析短直线轮廓或转换器生成的三次贝塞尔弧段。"""
    path = entity.path
    if len(path) > 1024 or not path.startswith("M") or any(c in path[1:] for c in "MQZ"):
        return []
    if entity.kind != "ARC" and "C" in path:
        return []
    return [(float(x), float(y)) for x, y in (pair.split(",") for pair in path[1:].replace("L", " ").replace("C", " ").split())]


def swing_symbols(entities: list[SvgEntity]) -> list[Symbol]:
    """用薄矩形长边查找四分之一圆的两条半径，按图层和实例路径隔离查找表。"""
    strips = {}
    arcs = []
    for entity in entities:
        lo, hi = entity.bounds.min, entity.bounds.max
        width, height = hi[0] - lo[0], hi[1] - lo[1]
        parent = (entity.id.rpartition("/")[0], entity.layer)
        if entity.kind == "ARC":
            if width > 0 and abs(width - height) < width * 1e-6:
                arcs.append((parent, entity))
            continue
        if not 0.02 * max(width, height) <= min(width, height) <= 0.18 * max(width, height) or min(width, height) <= 0:
            continue
        points = vertices(entity)
        if len(points) != 5 or points[0] != points[-1] or len(set(points)) != 4:
            continue
        for a, b in pairwise(points):
            if a[0] != b[0] and a[1] != b[1]:
                break
        else:
            axis = int(height > width)
            for level in (lo[1 - axis], hi[1 - axis]):
                key = parent, axis, round(lo[axis], 6), round(hi[axis], 6), round(level, 6)
                strips[key] = entity.id if key not in strips else None

    result = []
    for parent, arc in arcs:
        lo, hi = arc.bounds.min, arc.bounds.max
        radius = hi[0] - lo[0]
        points = vertices(arc)
        if len(points) < 4 or (len(points) - 1) % 3 or "C" not in arc.path:
            continue
        # 弧线首尾必须在对角，且圆心处两条半径恰好对应开、关两种门扇位置。
        if any(abs(abs(points[0][i] - points[-1][i]) - radius) > radius * 1e-6 for i in (0, 1)):
            continue
        for x in (lo[0], hi[0]):
            for y in (lo[1], hi[1]):
                a = strips.get((parent, 0, round(lo[0], 6), round(hi[0], 6), round(y, 6)))
                b = strips.get((parent, 1, round(lo[1], 6), round(hi[1], 6), round(x, 6)))
                if not a or not b or any(abs(dist((x, y), p) - radius) > radius * 1e-6 for p in points[::3]):
                    continue
                # 两端切线与半径正交，排除反向圆弧和装饰曲线。
                if any(
                    abs((p[0] - x) * (q[0] - p[0]) + (p[1] - y) * (q[1] - p[1])) > radius**2 * 1e-5
                    for p, q in ((points[0], points[1]), (points[-1], points[-2]))
                ):
                    continue
                result.append(Symbol("door", arc.bounds, arc.id, (a, b), (x, y), arc.layer))
    return result
