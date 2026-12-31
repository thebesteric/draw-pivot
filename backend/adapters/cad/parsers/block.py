from ezdxf.entities import DXFGraphic, Insert

from ..inspector import ObjectDiagnostics
from .base import ParseContext


class BlockParser:
    """处理块参照、阵列和实例属性，递归复用图元策略。"""

    kinds = ("INSERT",)

    def parse(self, obj: Insert, ctx: ParseContext) -> None:
        """由引擎执行插入、旋转、镜像和缩放，并记录变换失败的子对象。"""

        skipped_count = 0

        def skipped(entity: DXFGraphic, reason: str) -> None:
            """记录无法展开的图元，避免暴露转换器诊断详情。"""
            nonlocal skipped_count
            skipped_count += 1
            # 失败的子对象可能仍在块内坐标系中。使用独立路径，只保留来源，禁止套用父块坐标。
            layer = entity.dxf.get("layer", "0")
            layers = ctx.style.layers
            if layer != "0":
                layers = (layer, *(name for name in layers if name != layer))
            ObjectDiagnostics(
                ctx.diagnostics.summary, f"{ctx.key}/s{skipped_count}", ctx.handle, entity.dxftype(), layers
            ).fail("BLOCK_TRANSFORM_FAILED")

        # 阵列的每个实例已经带有偏移后的属性，父对象不能再输出一遍。
        if obj.mcount > 1:
            for index, instance in enumerate(obj.multi_insert(), 1):
                ctx.child(instance, str(index))
            return
        block = obj.block()
        children = obj.virtual_entities(skipped_entity_callback=skipped, redraw_order=True)
        count = 0
        for count, child in enumerate(children, 1):
            ctx.child(child, str(count))
        # 展开器会略过 ATTDEF。常量属性可能只存在于块定义中，此时把副本转换到实例坐标。
        tags = {a.dxf.tag.casefold() for a in obj.attribs}
        if block is not None:
            for index, definition in enumerate(block.attdefs()):
                if definition.is_const and definition.dxf.tag.casefold() not in tags:
                    ctx.child(definition.copy().transform(obj.matrix44()), f"c{index}")
                    count += 1
        # 仅含属性定义的块通过实例属性显示。真正的空块、缺失定义仍需提示。
        if not count and not (
            block is not None and obj.attribs and len(block) and all(e.dxftype() == "ATTDEF" for e in block)
        ):
            ctx.diagnostics.fail("EMPTY_BLOCK" if block is not None else "MISSING_BLOCK")
        for index, attribute in enumerate(obj.attribs):
            ctx.child(attribute, f"a{index}")
