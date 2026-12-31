from pathlib import Path

from backend.domain.cad import CadDocument, Geometry
from backend.schemas.cad import CadPreview, SvgEntity

from ..fonts import FontRegistry


def svg_path(entity: Geometry) -> str:
    """将控制点与路径指令组合为 SVG，普通折线使用隐式连续直线。"""
    if entity.text is not None:
        return ""
    coords = (f"{x:.15g},{y:.15g}" for x, y in entity.points)
    if not entity.commands:
        return "M" + " ".join(coords)
    return "".join(code + point for code, point in zip(entity.commands, coords, strict=True))


def render_preview(document: CadDocument, sheet_id: str, font_dir: Path | dict | None = None) -> CadPreview:
    """输出纯数值 SVG 路径和文字参数，由浏览器统一翻转 Y 轴。"""
    if sheet_id != "Model":
        raise NotImplementedError("Only model space is supported.")
    # 数万条路径通常只使用少量样式，共享画笔和字体以压缩预览响应。
    styles = list(dict.fromkeys(e.style for e in document.entities))
    indexes = {style: i for i, style in enumerate(styles)}
    fonts = FontRegistry(font_dir)
    for e in document.entities:
        if e.text and e.style.font:
            fonts.layout(e.id, e.text, e.style.font)
    for index, style in enumerate(styles):
        for i, label in enumerate(style.labels):
            fonts.layout(f"label-{index}-{i}", label.text, label.font)
    return CadPreview(
        glyphs=fonts.glyphs,
        runs=fonts.runs,
        font_usage=fonts.usage,
        font_dependencies=fonts.dependencies(),
        substitutions=fonts.substitutions,
        report=document.report,
        layers=document.layers,
        styles=styles,
        line_marks={e.id: e.line_marks for e in document.entities if e.line_marks},
        gradients={e.id: e.gradient for e in document.entities if e.gradient is not None},
        patterns={
            e.id: "".join(f"M{x:.15g},{y:.15g}L{u:.15g},{v:.15g}" for x, y, u, v in e.pattern_lines)
            for e in document.entities
            if e.pattern_lines is not None
        },
        entities=[
            SvgEntity(
                id=e.id,
                handle=e.handle,
                kind=e.kind,
                layer=e.layer,
                style_id=indexes[e.style],
                bounds=e.bounds,
                path=svg_path(e),
                text=e.text,
                height=e.height,
                angle=e.angle,
            )
            for e in document.entities
        ],
    )
