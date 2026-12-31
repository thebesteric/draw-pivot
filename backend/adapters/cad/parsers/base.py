from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ezdxf.entities import DXFGraphic

from backend.domain.cad import Bounds, EntityStyle, Geometry

from ..inspector import ObjectDiagnostics


@dataclass(slots=True)
class ParseContext:
    """单个图元的来源信息及子对象分发入口，解析器无需持有整个适配器。"""

    key: str
    handle: str
    layer: str
    kind: str
    depth: int
    visit: Callable[[DXFGraphic, str, str, EntityStyle, int], None]
    diagnostics: ObjectDiagnostics
    remaining_points: int
    style: EntityStyle

    def child(self, entity: DXFGraphic, suffix: str) -> None:
        """子对象使用独立路径，继承顶层句柄和所属图层。"""
        self.visit(entity, f"{self.key}/{suffix}", self.handle, self.style, self.depth + 1)

    def geometry(self, points: list[tuple[float, float]], bounds: Bounds | None = None, **attributes) -> Geometry:
        """组装源图几何，直线和文字按坐标范围计算边界。"""
        if bounds is None:
            xs, ys = zip(*points)
            bounds = Bounds(min=(min(xs), min(ys)), max=(max(xs), max(ys)))
        return Geometry(self.key, self.handle, self.layer, self.kind, bounds, points, self.style, **attributes)


class EntityParser(Protocol):
    """每项策略声明支持的类型并生成几何或递归分发子对象。"""

    kinds: tuple[str, ...]

    def parse(self, obj: DXFGraphic, ctx: ParseContext) -> Geometry | None:
        """提取实体或处理容器，容器不重复产生叶子图元。"""
        ...
