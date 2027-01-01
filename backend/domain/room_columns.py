"""从明确柱层的直角轮廓中选择与真实墙端相接的结构边。"""

from dataclasses import dataclass
from itertools import pairwise
from math import dist

from backend.domain.cad import Bounds
from backend.domain.room import Point, Wall


@dataclass(frozen=True, slots=True)
class Column:
    """独立保留柱的原始实例与顶点，未标定或无法验证时不得参与闭合。"""

    source: str
    points: tuple[Point, ...]

    def rectangle(self, scale: float) -> Bounds | None:
        """筛选与接墙共用同一套矩形柱尺度和直角校验，不凭柱层名称推断实体范围。"""
        if len(self.points) != 5 or self.points[0] != self.points[-1]:
            return None
        x, y = map(min, zip(*self.points))
        u, v = map(max, zip(*self.points))
        tolerance = 0.01 / scale
        if not (100 <= (u - x) * scale <= 2000 and 100 <= (v - y) * scale <= 2000):
            return None
        corners = {(x, y), (x, v), (u, y), (u, v)}
        for a, b in pairwise(self.points):
            if min(abs(a[0] - b[0]), abs(a[1] - b[1])) > tolerance:
                return None
            corner = next((p for p in corners if dist(a, p) <= tolerance), None)
            if not corner:
                return None
            corners.remove(corner)
        return Bounds(min=(x, y), max=(u, v))

    def connected_edges(self, walls: list[Wall], scale: float) -> list[Wall]:
        """要求闭合矩形柱至少有两个独立墙端接触，不能仅按附近端点距离猜测墙体。"""
        bounds = self.rectangle(scale)
        if not bounds:
            return []
        (x, y), (u, v) = bounds.min, bounds.max
        tolerance = 0.01 / scale
        # 仅查找来自原始直墙的端点。不能用另一根柱或门窗补线作为第二处依据。
        contacts = set()
        for wall in walls:
            for (a, b), (c, d) in ((wall.start, wall.end), (wall.end, wall.start)):
                if x - tolerance <= c <= u + tolerance and y - tolerance <= d <= v + tolerance:
                    continue
                if (
                    x - tolerance <= a <= u + tolerance
                    and y - tolerance <= b <= v + tolerance
                    and min(abs(a - x), abs(a - u), abs(b - y), abs(b - v)) <= tolerance
                ):
                    contacts.add((a, b))
        # 同一位置的重复墙段只算一次，至少两个不同墙端沿某一方向相距 50 毫米。
        if len(contacts) < 2 or max(max(values) - min(values) for values in zip(*contacts)) * scale < 50:
            return []
        return [Wall(start=start, end=end, source=self.source) for start, end in pairwise(self.points)]
