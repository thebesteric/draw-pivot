from ezdxf.entities import DXFGraphic
from ezdxf.path import Command, Path, bbox, make_path

from backend.domain.cad import Bounds, Geometry

from ..linetypes import place_labels
from .base import ParseContext

# 每个端点或控制点占一个字符，空格表示沿用同一条曲线指令。
COMMANDS = {Command.LINE_TO: "L", Command.CURVE3_TO: "Q ", Command.CURVE4_TO: "C  ", Command.MOVE_TO: "M"}


def path_geometry(path: Path, ctx: ParseContext) -> Geometry:
    """共享贝塞尔路径转换逻辑，按曲线实际极值而非控制点范围计算包围盒。"""
    points = [(p.x, p.y) for p in path.control_vertices()]
    if path.has_curves or path.has_sub_paths:
        commands = "M" + "".join(COMMANDS[c.type] for c in path)
        box = bbox([path], fast=False)
        bounds = Bounds(min=(box.extmin.x, box.extmin.y), max=(box.extmax.x, box.extmax.y))
        return ctx.geometry(points, bounds, commands=commands)
    return ctx.geometry(points)


class CurveParser:
    """统一提取直线、多段线、曲线和面轮廓。"""

    kinds = ("LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "ELLIPSE", "SPLINE", "SOLID", "TRACE", "3DFACE")

    def parse(self, obj: DXFGraphic, ctx: ParseContext) -> Geometry:
        """保留原始控制点，避免每次引用块都产生大量采样点。"""
        path = make_path(obj)
        geometry = path_geometry(path, ctx)
        if ctx.style.labels:
            geometry.line_marks = place_labels(path, ctx.style, ctx.diagnostics)
        return geometry
