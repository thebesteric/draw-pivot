"""把 DXF 属性解析为独立于绘图库的画笔，整个文档只读取一次符号表。"""

import math
from pathlib import PureWindowsPath

from ezdxf.colors import aci2rgb, int2rgb
from ezdxf.document import Drawing
from ezdxf.entities import DXFGraphic
from ezdxf.entities.ltype import compile_line_pattern

from backend.domain.cad import CadLayer, EntityStyle, FontStyle, LineLabel

from .inspector import Diagnostics
from .linetypes import read_labels, scaled_labels


def color(index: int, true_color: int | None) -> str:
    """真彩色优先，索引 7 在深色底图中显示为白色。"""
    if true_color is not None:
        return int2rgb(true_color).to_hex()
    return aci2rgb(index if 1 <= index <= 255 else 7).to_hex()


def positive(value: float, default: float = 1.0) -> float:
    """过滤异常比例，避免非有限数字进入 SVG。"""
    return value if math.isfinite(value) and value > 0 else default


class StyleResolver:
    """解析实体显式属性、随层属性和逐级随块属性。"""

    def __init__(self, doc: Drawing, diagnostics: Diagnostics):
        """建立大小写无关的图层、线型和字体索引。"""
        self.diagnostics = diagnostics
        self.scale = positive(doc.header.get("$LTSCALE", 1.0))
        self.default_weight = max(0, doc.header.get("$LWDEFAULT", 25)) / 100
        self.layers: dict[str, CadLayer] = {}
        for layer in doc.layers:
            d = layer.dxf
            self.layers[d.name.casefold()] = CadLayer(
                name=d.name,
                color=color(abs(d.color), d.get("true_color")),
                linetype=d.linetype,
                weight_mm=d.lineweight / 100 if d.lineweight >= 0 else self.default_weight,
                off=layer.is_off(),
                frozen=layer.is_frozen(),
                locked=layer.is_locked(),
            )
        self.patterns = {}
        self.fonts = {style.dxf.name.casefold(): style for style in doc.styles}
        self.font_handles = {style.dxf.handle: style for style in doc.styles}
        self.complex_types: dict[str, tuple[LineLabel, ...]] = {}
        for line in doc.linetypes:
            key = line.dxf.name.casefold()
            try:
                if line.pattern_tags.is_complex_type():
                    # 分别解析画线节奏与内嵌标记，缺少标记时仍保留原始虚线。
                    tags = line.pattern_tags.tags
                    length = next((tag.value for tag in tags if tag.code == 40), 0)
                    parts = [tag.value for tag in tags if tag.code == 49]
                    self.patterns[key] = compile_line_pattern(length, parts)
                    try:
                        self.complex_types[key] = read_labels(tags, self._line_font)
                    except (ArithmeticError, TypeError, ValueError, KeyError, AttributeError):
                        self.complex_types[key] = ()
                else:
                    self.patterns[key] = line.simplified_line_pattern()
            except (ArithmeticError, IndexError, TypeError, ValueError):
                self.patterns[key] = None

    def _line_font(self, handle: str) -> tuple[FontStyle, float]:
        """线型按样式句柄引用字体，固定字高参与组码 46 的缩放。"""
        style = self.font_handles.get(handle)
        return self._font(None, style), positive(style.dxf.height) if style else 1.0

    def layer(self, name: str) -> CadLayer:
        """保留缺失图层表项的图元，并为其分配可独立控制的默认图层。"""
        key = name.casefold()
        if key not in self.layers:
            self.layers[key] = CadLayer(
                name=name,
                color="#ffffff",
                linetype="Continuous",
                weight_mm=self.default_weight,
                off=False,
                frozen=False,
                locked=False,
            )
        return self.layers[key]

    def resolve(self, obj: DXFGraphic, layer: CadLayer, parent: EntityStyle | None) -> EntityStyle:
        """先选择有效图层，再分别解析颜色、线型和线宽各自的继承规则。"""
        d = obj.dxf
        if d.hasattr("true_color") or 1 <= d.color <= 255:
            rgb = color(d.color, d.get("true_color"))
        elif d.color == 0:
            rgb = parent.color if parent else "#ffffff"
        else:
            rgb = layer.color

        weight = d.lineweight
        if weight == -1:
            width = layer.weight_mm
        elif weight == -2 and parent:
            width = parent.weight_mm
        else:
            width = weight / 100 if weight >= 0 else self.default_weight

        name = d.linetype
        if name.casefold() == "bylayer":
            name = layer.linetype
        elif name.casefold() == "byblock":
            name = parent.linetype if parent else "Continuous"
        pattern = self.patterns.get(name.casefold())
        factor = self.scale * positive(d.ltscale)
        dashes = tuple(length * factor for length in (pattern or ()))
        labels = ()
        if pattern is None or len(dashes) > 64 or any(not math.isfinite(v) or v < 0 for v in dashes):
            self.diagnostics.approximate["LINETYPE_AS_SOLID"] += 1
            dashes = ()
        elif name.casefold() in self.complex_types and obj.dxftype() not in {"INSERT", "DIMENSION"}:
            labels = scaled_labels(self.complex_types[name.casefold()], factor)
            if not labels or not dashes:
                self.diagnostics.approximate["COMPLEX_LINETYPE"] += 1
                labels = ()
        # 子图元即使有独立图层，关闭外层参照时仍需隐藏，保留顺序并去重。
        layers = (layer.name,)
        if parent:
            layers += tuple(n for n in parent.layers if n != layer.name)
        font = self._font(obj) if obj.dxftype() in {"TEXT", "MTEXT", "ATTRIB", "ATTDEF"} else None
        return EntityStyle(
            color=rgb, linetype=name, weight_mm=width, layers=layers, dashes=dashes, font=font, labels=labels
        )

    def _font(self, obj: DXFGraphic | None, style=None) -> FontStyle:
        """从文字样式和大字体选择本地中文字体族，仅返回受控标识和文件名。"""
        name = obj.dxf.style if obj else style.dxf.name if style else "Standard"
        if obj:
            style = self.fonts.get(name.casefold())
        face = big = family = ""
        italic = bold = False
        if style is not None:
            face = PureWindowsPath(style.dxf.font or "").name
            big = PureWindowsPath(style.dxf.bigfont or "").name
            family, italic, bold = style.get_extended_font_data()
        label = " / ".join(filter(None, (face, big))) or PureWindowsPath(family or name).name
        choices = {
            "fang": ("simfang", "仿宋", "fangsong", "gbcbig", "gbenor", "gbeitc"),
            "kai": ("simkai", "楷体", "kaiti"),
            "hei": ("simhei", "黑体", "heiti"),
            "song": ("simsun", "宋体", "hz", "hztxt", "songti"),
            "sans": ("msyh", "微软雅黑", "yahei"),
            "arial": ("arial",),
        }
        # 优先大字体和具体字体，样式名称可能与实际配置的字体无关。
        match = next(
            (
                key
                for hint in (big, face, family, name)
                for key, aliases in choices.items()
                if any(alias in hint.casefold() for alias in aliases)
            ),
            None,
        )
        substitute = bool(big) or face.lower().endswith(".shx") or match is None or not (face or family)
        if obj is None:
            anchor, baseline = "start", "alphabetic"
            width = positive(style.dxf.width) if style else 1.0
        elif obj.dxftype() == "MTEXT":
            d = obj.dxf
            row, col = divmod(max(0, min(d.attachment_point - 1, 8)), 3)
            anchor = ("start", "middle", "end")[col]
            baseline = ("text-before-edge", "central", "text-after-edge")[row]
            width = 1.0
        else:
            align = obj.get_align_enum().name
            anchor = (
                "end"
                if align.endswith("RIGHT")
                else "middle"
                if align.endswith("CENTER") or align == "MIDDLE"
                else "start"
            )
            baseline = "alphabetic"
            for prefix, position in (("TOP", "text-before-edge"), ("MIDDLE", "central"), ("BOTTOM", "text-after-edge")):
                if align.startswith(prefix):
                    baseline = position
            width = positive(obj.dxf.width)
        return FontStyle(
            source=label[:160],
            family=match or "sans",
            substitute=substitute,
            anchor=anchor,
            baseline=baseline,
            width=width,
            italic=italic,
            bold=bold,
        )
