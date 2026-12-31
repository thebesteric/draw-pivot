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
        self.styles = StyleResolver(self.doc, self.diagnostics)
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
        parser = self.registry.get(kind)
        if parser is None:
            self.diagnostics.failed[kind] += 1
            return
        try:
            style = self.styles.resolve(obj, source_layer, parent)
            ctx = ParseContext(
                key,
                handle,
                source_layer.name,
                kind,
                depth,
                self._expand,
                self.diagnostics,
                self.max_points - self.vertices,
                style,
            )
            geometry = parser.parse(obj, ctx)
            if geometry is None:
                return
            points = geometry.points
            if not points or not all(math.isfinite(x) and math.isfinite(y) for x, y in points):
                self.diagnostics.failed[kind] += 1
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
            self.diagnostics.failed[kind] += 1

    def inspect(self, source: str) -> InspectionReport:
        """汇总当前文件的预检结果，避免重复读图。"""
        return inspector.inspect(source, self.doc, self.version, self.entities, self.diagnostics)

    def extract(self, source: str, selection: Bounds | None) -> CadDocument:
        """按源图包围盒筛选候选对象，保留跨越选区边界的完整几何。"""
        entities = self.entities if selection is None else [e for e in self.entities if selection.intersects(e.bounds)]
        return CadDocument(self.inspect(source), entities, list(self.styles.layers.values()))

    def render_preview(self, document: CadDocument, sheet_id: str) -> CadPreview:
        """输出纯数值 SVG 路径和文字参数，由浏览器统一翻转 Y 轴。"""
        return svg.render_preview(document, sheet_id, self.font_dir)
