from collections import Counter
from dataclasses import dataclass, field

from ezdxf.document import Drawing

from backend.domain.cad import Bounds, Geometry, InspectionReport, Issue

UNITS = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m", 7: "km", 10: "yd"}


@dataclass
class Diagnostics:
    """每份图纸独立统计正常省略、解析失败和近似显示，避免把空属性误报为缺失几何。"""

    failed: Counter[str] = field(default_factory=Counter)
    ignored: Counter[str] = field(default_factory=Counter)
    approximate: Counter[str] = field(default_factory=Counter)
    remaining_marks: int = 24000


def inspect(
    source: str, doc: Drawing, version: str, entities: list[Geometry], diagnostics: Diagnostics
) -> InspectionReport:
    """原始计数按模型空间顶层对象统计，边界按可见对象的世界坐标统计。"""
    unit = UNITS.get(doc.header.get("$INSUNITS", 0))
    issues = []
    if not unit:
        issues.append(
            Issue(
                code="UNIT_UNCONFIRMED",
                message="源图单位未知，请确认单位后再换算尺寸。",
                blocks=["measure", "generate", "finalize_dwg"],
            )
        )
    if diagnostics.failed:
        issues.append(
            Issue(
                code="PARTIAL_GEOMETRY",
                message="部分图元无法显示，请对照原图核实。",
                blocks=["generate", "finalize_dwg"],
            )
        )
    if diagnostics.approximate:
        issues.append(
            Issue(
                code="APPROXIMATE_GEOMETRY", message="部分对象采用近似样式，请对照原件核验。", blocks=["finalize_dwg"]
            )
        )
    dependencies = sorted({b.name for b in doc.blocks if b.block.is_xref or b.block.is_xref_overlay})
    if dependencies:
        issues.append(
            Issue(
                code="XREF_UNRESOLVED",
                message="存在外部参照，未加载外部图纸。",
                blocks=["generate", "finalize_dwg"],
            )
        )
    issues.append(
        Issue(
            code="PREVIEW_ONLY",
            message="仅预览模型空间。曲线和文字为近似显示，未核验字体、图片及转换中丢失的对象。",
            blocks=["finalize_dwg"],
        )
    )
    bounds = None
    if entities:
        bounds = Bounds(
            min=tuple(min(e.bounds.min[i] for e in entities) for i in (0, 1)),
            max=tuple(max(e.bounds.max[i] for e in entities) for i in (0, 1)),
        )
    else:
        issues.append(
            Issue(
                code="EMPTY_MODEL",
                message="模型空间没有可显示的二维图元。",
                blocks=["measure", "generate", "finalize_dwg"],
            )
        )
    return InspectionReport(
        source_id=source,
        adapter="libredwg-ezdxf",
        dwg_version=version,
        source_unit=unit,
        bounds_source=bounds,
        layers=[layer.dxf.name for layer in doc.layers],
        layouts=list(doc.layout_names()),
        entity_counts=Counter(obj.dxftype() for obj in doc.modelspace()),
        dependencies=dependencies,
        unsupported_objects=sorted(diagnostics.failed),
        rendered_counts=Counter(e.kind for e in entities),
        failed_counts=diagnostics.failed,
        ignored_counts=diagnostics.ignored,
        approximate_counts=diagnostics.approximate,
        issues=issues,
    )
