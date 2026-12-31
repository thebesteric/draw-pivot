import math

from ezdxf.entities import Hatch
from ezdxf.path import from_hatch_boundary_path, to_multi_path
from ezdxf.render.hatching import HatchingError, hatch_boundary_paths, hatch_paths, pattern_baselines

from backend.domain.cad import Bounds, Geometry, LinearGradient

from .base import ParseContext
from .curve import path_geometry


class HatchParser:
    """按孤岛规则提取填充边界，将图案裁剪为可直接绘制的线段。"""

    kinds = ("HATCH",)

    def parse(self, obj: Hatch, ctx: ParseContext) -> Geometry:
        """将外环和孔洞放在同一复合路径中，保留图案不可绘制时的有效边界。"""
        ocs = obj.ocs()
        loops = []
        for boundary in obj.paths.rendering_paths(obj.dxf.hatch_style):
            path = from_hatch_boundary_path(boundary, ocs, elevation=obj.dxf.elevation.z)
            for loop in path.sub_paths():
                if len(loop):
                    loop.close()
                    loops.append(loop)
        if not loops:
            raise ValueError("Hatch has no usable boundary.")
        geometry = path_geometry(to_multi_path(loops), ctx)
        # 退化到水平或竖直直线的边界无法形成填充面，保留路径和实例编号供定位。
        if any(lo == hi for lo, hi in zip(geometry.bounds.min, geometry.bounds.max, strict=True)):
            geometry.pattern_lines = []
            ctx.diagnostics.approximate("DEGENERATE_HATCH")
            return geometry
        if obj.dxf.solid_fill:
            if obj.gradient and obj.gradient.kind:
                geometry.gradient = self._gradient(obj, geometry.bounds)
                if not geometry.gradient:
                    ctx.diagnostics.approximate("GRADIENT_AS_SOLID")
            return geometry

        # 有效图案使用原始已旋转、缩放的基线。过密图案只展示轮廓，不能误涂为实心。
        limit = min(30000, max(0, (ctx.remaining_points - len(geometry.points)) // 2))
        try:
            geometry.pattern_lines = self._pattern(obj, limit)
        except (HatchingError, ArithmeticError, ValueError, IndexError):
            geometry.pattern_lines = []
        if not geometry.pattern_lines:
            ctx.diagnostics.approximate("PATTERN_OUTLINE")
        return geometry

    @staticmethod
    def _gradient(obj: Hatch, bounds: Bounds) -> LinearGradient | None:
        """将双颜色线性渐变方向转换到世界坐标，把边界投影到渐变轴上。"""
        g = obj.gradient
        if g.name != "LINEAR" or g.one_color or g.centered or g.number_of_colors != 2:
            return None
        angle = math.radians(g.rotation)
        direction = obj.ocs().to_wcs((math.cos(angle), math.sin(angle), 0))
        norm = math.hypot(direction.x, direction.y)
        if not math.isfinite(norm) or norm < 1e-12:
            return None
        ux, uy = direction.x / norm, direction.y / norm
        x, y = bounds.min
        width, height = bounds.max[0] - x, bounds.max[1] - y
        radius = (abs(ux) * width + abs(uy) * height) / 2
        if not radius:
            return None
        cx, cy = x + width / 2, y + height / 2
        return LinearGradient(
            start=(cx - ux * radius, cy - uy * radius),
            end=(cx + ux * radius, cy + uy * radius),
            first=g.color1.to_hex(),
            last=g.color2.to_hex(),
        )

    @staticmethod
    def _pattern(obj: Hatch, limit: int) -> list[tuple[float, float, float, float]]:
        """在对象坐标内与曲线、孔洞求交，分解虚线后只做一次世界坐标变换。"""
        loops = hatch_boundary_paths(obj, filter_text_boxes=False)
        ocs = obj.ocs()
        z = obj.dxf.elevation.z
        result = []
        for base in pattern_baselines(obj, jiggle_origin=False):
            for line in hatch_paths(base, loops):
                for start, end in base.pattern_renderer(line.distance).render(line.start, line.end):
                    if len(result) >= limit:
                        return []
                    a = ocs.to_wcs((start.x, start.y, z))
                    b = ocs.to_wcs((end.x, end.y, z))
                    coords = (a.x, a.y, b.x, b.y)
                    if not all(map(math.isfinite, coords)):
                        return []
                    result.append(coords)
        return result
