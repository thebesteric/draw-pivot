import math
from collections import defaultdict
from collections.abc import Iterator

from ezdxf.entities import Hatch
from ezdxf.math import Matrix44, Vec2
from ezdxf.path import Path, bbox, from_hatch_boundary_path, to_multi_path
from ezdxf.render.hatching import HatchBaseLine, HatchingError, hatch_boundary_paths, intersect_path, pattern_baselines

from backend.domain.cad import Geometry, LinearGradient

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
        boundary_path = to_multi_path(loops)
        geometry = path_geometry(boundary_path, ctx)
        # 退化到水平或竖直直线的边界无法形成填充面，保留路径和实例编号供定位。
        if any(lo == hi for lo, hi in zip(geometry.bounds.min, geometry.bounds.max, strict=True)):
            geometry.pattern_lines = []
            ctx.diagnostics.approximate("DEGENERATE_HATCH")
            return geometry
        if obj.dxf.solid_fill:
            if obj.gradient and obj.gradient.kind:
                geometry.gradient = self._gradient(obj, boundary_path)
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
    def _gradient(obj: Hatch, boundary: Path) -> LinearGradient | None:
        """按原始填充的局部坐标计算等色线，投影真实边界得到双色渐变的起止点。"""
        g = obj.gradient
        if g.name != "LINEAR" or g.one_color or g.centered or g.number_of_colors != 2:
            return None
        angle = math.radians(g.rotation)
        # ezdxf 已变换块内边界，但保留局部渐变角。直接父参照的矩阵已包含外层变换。
        block = obj.source_block_reference
        original = obj.origin_of_copy if block is not None else obj
        ocs = (original or obj).ocs()
        direction = ocs.to_wcs((math.cos(angle), math.sin(angle), 0))
        stripe = ocs.to_wcs((-math.sin(angle), math.cos(angle), 0))
        if block is not None:
            matrix = block.matrix44()
            direction = matrix.transform_direction(direction)
            stripe = matrix.transform_direction(stripe)
        # 非等比缩放后渐变轴仍垂直于等色线。镜像只改变轴向，不交换原始色标。
        normal = Vec2(stripe.y, -stripe.x)
        sign = normal.dot(Vec2(direction))
        if not math.isfinite(sign) or abs(sign) < 1e-12:
            return None
        axis = normal.normalize(1 if sign > 0 else -1)
        # 先旋转到轴坐标系再求极值，避免斜向填充外接矩形的空角拉长色带。
        box = bbox([boundary.transform(Matrix44.z_rotate(-axis.angle))], fast=False)
        if box.extmax.x <= box.extmin.x:
            return None
        offset = axis.orthogonal() * box.center.y
        return LinearGradient(
            start=tuple(offset + axis * box.extmin.x),
            end=tuple(offset + axis * box.extmax.x),
            first=g.color1.to_hex(),
            last=g.color2.to_hex(),
        )

    @staticmethod
    def _segments(base: HatchBaseLine, loops: list[Path], limit: int) -> Iterator[tuple[Vec2, Vec2]]:
        """沿每条图案线按投影距离配对交点，按奇偶规则裁去孔洞并保持虚线相位。"""
        groups: dict[float, list[Vec2]] = defaultdict(list)
        count = 0
        for loop in loops:
            for hit, distance in intersect_path(base, loop):
                # 同一基线序号产生完全相同的距离。提前限制交点总量，避免密集图案耗尽内存。
                count += 1
                if count > 4 * limit:
                    raise HatchingError("Hatch intersection budget exceeded.")
                groups[distance].append(hit.p0)
        for distance, points in groups.items():
            # 近竖线的横坐标存在浮点抖动，按 (x, y) 排序会把孔洞两端错误连在一起。
            points.sort(key=base.direction.dot)
            renderer = base.pattern_renderer(distance)
            for index in range(1, len(points), 2):
                yield from renderer.render(points[index - 1], points[index])

    @staticmethod
    def _pattern(obj: Hatch, limit: int) -> list[tuple[float, float, float, float]]:
        """在对象坐标内与曲线、孔洞求交，分解虚线后只做一次世界坐标变换。"""
        loops = hatch_boundary_paths(obj, filter_text_boxes=False)
        ocs = obj.ocs()
        z = obj.dxf.elevation.z
        result = []
        for base in pattern_baselines(obj, jiggle_origin=False):
            for start, end in HatchParser._segments(base, loops, limit):
                if len(result) >= limit:
                    return []
                a = ocs.to_wcs((start.x, start.y, z))
                b = ocs.to_wcs((end.x, end.y, z))
                coords = (a.x, a.y, b.x, b.y)
                if not all(map(math.isfinite, coords)):
                    return []
                result.append(coords)
        return result
