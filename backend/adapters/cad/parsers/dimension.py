from ezdxf.entities import Dimension

from .base import ParseContext


class DimensionParser:
    """将尺寸标注展开为线条和文字，保留对应标注句柄。"""

    kinds = ("DIMENSION",)

    def parse(self, obj: Dimension, ctx: ParseContext) -> None:
        """使用标注自带的几何，未提供几何时交给预检报告。"""
        count = 0
        for count, child in enumerate(obj.virtual_entities(), 1):
            ctx.child(child, str(count))
        if not count:
            ctx.diagnostics.fail("EMPTY_DIMENSION")
