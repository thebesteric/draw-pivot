import math

from ezdxf.entities import DXFGraphic
from ezdxf.math import arc_angle_span_deg, arc_angle_span_rad
from ezdxf.path import Command, Path, bbox, make_path

from backend.domain.cad import Bounds, Geometry

from ..linetypes import place_labels
from .base import ParseContext

# 每个端点或控制点占一个字符，空格表示沿用同一条曲线指令。
COMMANDS = {Command.LINE_TO: "L", Command.CURVE3_TO: "Q ", Command.CURVE4_TO: "C  ", Command.MOVE_TO: "M"}


def curve_segments(obj: DXFGraphic) -> int:
    """按圆锥曲线的半径和跨度控制贝塞尔近似误差，每个象限最多细分两段。"""
    kind = obj.dxftype()
    if kind not in {"CIRCLE", "ARC", "ELLIPSE"}:
        return 1
    dxf = obj.dxf
    if kind == "ELLIPSE":
        radius = dxf.major_axis.magnitude
        span = arc_angle_span_rad(dxf.start_param, dxf.end_param)
    else:
        radius = abs(dxf.radius)
        span = math.tau if kind == "CIRCLE" else math.radians(arc_angle_span_deg(dxf.start_angle, dxf.end_angle))

    # 标准圆弧三次贝塞尔的最大径向偏差按长半轴放大，可保守估计椭圆偏差。
    # 0.01 为图纸坐标单位的细分目标。小圆沿用原分段，大圆限制额外控制点数量。
    minimum = max(1, math.ceil(span / (math.pi / 2)))
    for count in range(minimum, minimum * 2):
        angle = span / (4 * count)
        excess = 4 / 27 * math.sin(angle) ** 6 / math.cos(angle) ** 2
        if radius * excess / (math.sqrt(1 + excess) + 1) <= 0.01:
            return count
    return minimum * 2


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
        path = make_path(obj, segments=curve_segments(obj))
        geometry = path_geometry(path, ctx)
        if ctx.style.labels:
            geometry.line_marks = place_labels(path, ctx.style, ctx.diagnostics)
        return geometry
