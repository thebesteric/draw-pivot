import math
from pathlib import Path

import ezdxf
from ezdxf.entities import DXFGraphic

from backend.adapters.cad import CadAdapter
from backend.domain.cad import Bounds, CadDocument, EntityStyle, Geometry, InspectionReport
from backend.schemas.cad import CadPreview

from . import inspector
from .parsers.base import ParseContext
from .registry import ParserRegistry, default_registry
from .renderers import svg
from .styles import StyleResolver


def trusted_bounds(obj: DXFGraphic) -> Bounds | None:
    """只使用已变换到世界坐标的有限顶点，跳过无限线、代理对象和未知坐标系。"""
    try:
        if obj.dxftype() == "MESH":
            points = obj.vertices
        elif obj.dxftype() == "IMAGE":
            points = obj.boundary_path_wcs()
        elif obj.dxftype() == "LEADER" and not obj.dxf.get("path_type", 0):
            points = obj.vertices
        else:
            return None
        # 不为诊断再次展开复杂几何，也不把缺失范围退化成原点。
        if not 2 <= len(points) <= 10000:
            return None
        xs, ys = zip(*((float(p[0]), float(p[1])) for p in points))
        if not all(map(math.isfinite, xs)) or not all(map(math.isfinite, ys)):
            return None
        if min(xs) == max(xs) and min(ys) == max(ys):
            return None
        return Bounds(min=(min(xs), min(ys)), max=(max(xs), max(ys)))
    except (ezdxf.DXFError, ArithmeticError, ValueError, TypeError, AttributeError, IndexError):
        return None


class DrawingLimit(Exception):
    """表示图纸展开深度、图元或顶点数超出预览预算。"""

    def __init__(self, status: int, message: str):
        """保存可由父进程区分的退出状态，避免回传图纸内容。"""
        super().__init__(message)
        self.status = status


class LibreDwgAdapter(CadAdapter):
    """将单份 DWG 的临时交换文件转换成带原始句柄的二维模型空间快照。"""

    def __init__(
        self,
        path: Path,
        version: str,
        max_entities: int = 80000,
        max_points: int = 800000,
        registry: ParserRegistry | None = None,
        include_hidden: bool = False,
        font_dir: Path | dict | None = None,
    ):
        """只读取已转换的本地文件，不自动查找外部图纸或字体。"""
        self.doc = ezdxf.readfile(path)
        self.version = version
        self.registry = registry or default_registry()
        self.max_entities = max_entities
        self.max_points = max_points
        self.entities: list[Geometry] = []
        self.diagnostics = inspector.Diagnostics()
        self.visited = self.vertices = 0
        self.styles = StyleResolver(self.doc)
        self.include_hidden = include_hidden
        self.font_dir = font_dir
        # 保留模型空间的重绘顺序，尤其是遮罩和遮罩之后绘制的文字。
        for index, entity in enumerate(self.doc.modelspace().entities_in_redraw_order()):
            handle = entity.dxf.handle or f"@{index}"
            self._expand(entity, handle, handle, None, 0)

    def _expand(self, obj: DXFGraphic, key: str, handle: str, parent: EntityStyle | None, depth: int) -> None:
        """递归展开块和标注，继承零图层并保留顶层参照句柄。"""
        self.visited += 1
        if depth > 24 or self.visited > self.max_entities * 3:
            raise DrawingLimit(4, "Drawing exceeds the block expansion budget.")
        kind = obj.dxftype()
        layer = obj.dxf.get("layer", "0")
        if layer == "0" and parent:
            layer = parent.layers[0]
        source_layer = self.styles.layer(layer)
        # 浏览器预览可临时启用关闭或冻结的图层，业务提取仍默认只读可见层。
        if (not self.include_hidden and (source_layer.off or source_layer.frozen)) or obj.dxf.get("invisible", 0):
            return
        # 零图层继承实际层，外层参照也会影响子图元的可见性，诊断与正常绘制共用同一条图层链。
        layers = (source_layer.name,)
        if parent:
            layers += tuple(name for name in parent.layers if name != source_layer.name)
        diagnostics = inspector.ObjectDiagnostics(self.diagnostics, key, handle, kind, layers)
        parser = self.registry.get(kind)
        if parser is None:
            # 超过明细预算后只累计次数，不再读取额外的网格顶点。
            bounds = trusted_bounds(obj) if self.diagnostics.recorded["failed"] < inspector.DETAIL_LIMIT else None
            diagnostics.fail("UNSUPPORTED_ENTITY", bounds)
            return
        try:
            style = self.styles.resolve(obj, source_layer, parent, diagnostics)
            ctx = ParseContext(
                key,
                handle,
                source_layer.name,
                kind,
                depth,
                self._expand,
                diagnostics,
                self.max_points - self.vertices,
                style,
            )
            geometry = parser.parse(obj, ctx)
            if geometry is None:
                return
            points = geometry.points
            if not points or not all(math.isfinite(x) and math.isfinite(y) for x, y in points):
                diagnostics.fail("INVALID_GEOMETRY")
                return
            if len(self.entities) >= self.max_entities:
                raise DrawingLimit(5, "Drawing exceeds the visible entity budget.")
            self.vertices += len(points) + 2 * len(geometry.pattern_lines or ())
            if self.vertices > self.max_points:
                raise DrawingLimit(6, "Drawing exceeds the control point budget.")
            self.entities.append(geometry)
        except (
            ezdxf.DXFError,
            ArithmeticError,
            ValueError,
            TypeError,
            AttributeError,
            IndexError,
            NotImplementedError,
        ):
            # 局部损坏的对象必须在报告中列出，仍允许查看其余可读图形。
            diagnostics.fail("PARSE_FAILED")

    def inspect(self, source: str) -> InspectionReport:
        """汇总当前文件的预检结果，避免重复读图。"""
        return inspector.inspect(source, self.doc, self.version, self.entities, self.diagnostics)

    def extract(self, source: str, selection: Bounds | None) -> CadDocument:
        """按源图包围盒筛选候选对象，保留跨越选区边界的完整几何。"""
        entities = self.entities if selection is None else [e for e in self.entities if selection.intersects(e.bounds)]
        report = self.inspect(source)
        if selection is not None and report.objects:
            # 汇总仍覆盖整图，选区之外的实例在本次预览里不能高亮。
            report.objects = self.diagnostics.snapshot(entities)
        return CadDocument(report, entities, list(self.styles.layers.values()))

    def render_preview(self, document: CadDocument, sheet_id: str) -> CadPreview:
        """输出纯数值 SVG 路径和文字参数，由浏览器统一翻转 Y 轴。"""
        return svg.render_preview(document, sheet_id, self.font_dir)
