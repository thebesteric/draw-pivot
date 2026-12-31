from ezdxf.entities import Point
from ezdxf.path import make_path, to_multi_path
from ezdxf.render.point import virtual_entities

from backend.domain.cad import Geometry

from .base import ParseContext
from .curve import path_geometry


class PointParser:
    """按图纸点样式提取点标记，定义点仍保留原始图层供浏览器切换。"""

    kinds = ("POINT",)

    def parse(self, obj: Point, ctx: ParseContext) -> Geometry | None:
        """固定尺寸符号沿用源图单位，普通点通过圆头零长度线显示。"""
        header = obj.doc.header
        mode = header.get("$PDMODE", 0)
        if mode == 1:
            ctx.diagnostics.summary.ignored["HIDDEN_POINT"] += 1
            return None
        if mode == 0:
            p = obj.dxf.location
            return ctx.geometry([(p.x, p.y)] * 2)
        size = header.get("$PDSIZE", 0)
        if size <= 0:
            # 相对视口尺寸没有固定世界长度，使用图纸初始视图高度估算。
            size = header.get("$VIEWSIZE", 100) * ((abs(size) or 5) / 100)
            ctx.diagnostics.approximate("RELATIVE_POINT_SIZE")
        paths = (make_path(part) for part in virtual_entities(obj, pdsize=size, pdmode=mode))
        return path_geometry(to_multi_path(paths), ctx)
