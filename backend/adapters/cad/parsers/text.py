import math

from ezdxf.entities import MText, Text

from backend.domain.cad import Geometry

from .base import ParseContext


class TextParser:
    """解析单行、多行文字及块属性的文本、插入点和方向。"""

    kinds = ("TEXT", "MTEXT", "ATTRIB", "ATTDEF")

    def parse(self, obj: Text | MText, ctx: ParseContext) -> Geometry | None:
        """将文字定位到世界坐标并剥离格式控制符。"""
        multiline = ctx.kind == "MTEXT"
        # 单行居中与右对齐文字使用对齐点；多行文字已使用世界坐标。
        point = obj.dxf.insert if multiline else obj.ocs().to_wcs(obj.get_placement()[1])
        text = obj.plain_text()
        height = obj.dxf.char_height if multiline else obj.dxf.height
        angle = obj.get_rotation() if multiline else obj.dxf.rotation
        attribute = ctx.kind in {"ATTRIB", "ATTDEF"}
        if attribute and obj.is_invisible:
            ctx.diagnostics.ignored["INVISIBLE_ATTRIBUTE"] += 1
            return None
        if not text.strip():
            ctx.diagnostics.ignored["EMPTY_ATTRIBUTE" if attribute else "EMPTY_TEXT"] += 1
            return None
        if not math.isfinite(height) or not math.isfinite(angle) or height <= 0:
            ctx.diagnostics.failed[ctx.kind] += 1
            return None
        return ctx.geometry([(point.x, point.y)], text=text, height=height, angle=angle)
