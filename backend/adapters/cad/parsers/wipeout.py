from ezdxf.entities import Wipeout

from backend.domain.cad import Geometry

from .base import ParseContext


class WipeoutParser:
    """提取遮罩的世界坐标边界，交由渲染器按原图顺序覆盖已绘制图形。"""

    kinds = ("WIPEOUT",)

    def parse(self, obj: Wipeout, ctx: ParseContext) -> Geometry:
        """矩形和多边形遮罩共用闭合边界，退化遮罩不参与绘制。"""
        points = [(p.x, p.y) for p in obj.boundary_path_wcs()]
        if len(set(points)) < 3:
            raise ValueError("Invalid wipeout boundary.")
        if points[-1] != points[0]:
            points.append(points[0])
        return ctx.geometry(points)
