from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from ezdxf.document import Drawing

from backend.domain.cad import Bounds, DiagnosticObject, Geometry, InspectionReport, Issue

UNITS = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m", 7: "km", 10: "yd"}
DETAIL_LIMIT = 100


@dataclass
class Diagnostics:
    """每份图纸独立统计正常省略、解析失败和近似显示，避免把空属性误报为缺失几何。"""

    failed: Counter[str] = field(default_factory=Counter)
    ignored: Counter[str] = field(default_factory=Counter)
    approximate: Counter[str] = field(default_factory=Counter)
    remaining_marks: int = 24000
    objects: list[DiagnosticObject] = field(default_factory=list)
    recorded: Counter[str] = field(default_factory=Counter)

    def snapshot(self, entities: list[Geometry]) -> list[DiagnosticObject]:
        """仅当路径最终生成了几何时启用精确定位，容器异常不能指向它的任意子图元。"""
        if not self.objects:
            return []
        paths = {item.path for item in self.objects if item.category == "approximate"}
        available = {entity.id for entity in entities if entity.id in paths}
        return [
            item.model_copy(update={"location": "entity"}) if item.category == "approximate" and item.path in available else item
            for item in self.objects
        ]


@dataclass(slots=True)
class ObjectDiagnostics:
    """按实例传递来源，递归解析子对象时保持父对象的诊断上下文不变。"""

    summary: Diagnostics
    path: str
    handle: str
    kind: str
    layers: tuple[str, ...]

    def fail(self, reason: str, bounds: Bounds | None = None) -> None:
        """保留按图元类型统计的失败总数，另记具体原因。"""
        self.summary.failed[self.kind] += 1
        self._record("failed", reason, bounds)

    def approximate(self, reason: str) -> None:
        """记录近似显示原因，实际可定位性在图元完成后确认。"""
        self.summary.approximate[reason] += 1
        self._record("approximate", reason, None)

    def _record(self, category: Literal["failed", "approximate"], reason: str, bounds: Bounds | None) -> None:
        """失败与近似分别限量，避免大量普通降级挤掉失败对象。"""
        if self.summary.recorded[category] >= DETAIL_LIMIT:
            return
        self.summary.recorded[category] += 1
        self.summary.objects.append(
            DiagnosticObject(
                category=category,
                reason=reason,
                path=self.path,
                handle=self.handle,
                layers=self.layers,
                kind=self.kind,
                location="bounds" if bounds else "source",
                bounds=bounds,
            )
        )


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
        objects=diagnostics.snapshot(entities),
        omitted_counts={
            category: counts.total() - diagnostics.recorded[category]
            for category, counts in (("failed", diagnostics.failed), ("approximate", diagnostics.approximate))
            if counts.total() > diagnostics.recorded[category]
        },
        issues=issues,
    )
