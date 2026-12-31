"""把受信任字体中的轮廓和笔画归一化到单位字高。"""

import math
from io import BytesIO
from pathlib import Path

from ezdxf.fonts.shapefile import FontEmbedding, ShapeRenderer, shx_load
from ezdxf.fonts.ttfonts import PathPen
from ezdxf.path import Command
from ezdxf.path import Path as StrokePath
from fontTools.ttLib import TTFont

from backend.schemas.cad import SvgGlyph

from .bigfont import BigFont


class StrokeRenderer(ShapeRenderer):
    """约束字形引用次数，避免缺失子形时静默输出不完整笔画。"""

    def __init__(self, face, dual: bool):
        """以水平书写模式初始化独立的字形绘制状态。"""
        super().__init__(StrokePath(), face.get_codes)
        self.dual = dual
        self.symbols = face.shapes
        self.grid_scale = 1.0
        self.remaining = 128

    def render(self, shape_number: int, reset_to_baseline: bool = False) -> None:
        """识别双向中文字体的开始和结束标记，其他引用按常规子形展开。"""
        if self.dual and shape_number in (0x8E, 0x8F) and shape_number not in self.symbols:
            return
        self.remaining -= 1
        if self.remaining < 0:
            raise ValueError("Excessive subshape references.")
        super().render(shape_number, reset_to_baseline)
        # 双向大字体可在起笔子形内调整坐标单位，收笔时又恢复原比例。
        if self.dual and shape_number == 0x8E:
            self.grid_scale = self.vector_length


def load_face(file: Path, data: bytes | None = None):
    """只处理注册过的本地文件，字体集合取首个字面。"""
    if data is None:
        data = file.read_bytes()
    if file.suffix.lower() != ".shx":
        font = TTFont(BytesIO(data), fontNumber=0)
        if "OS/2" in font and font["OS/2"].fsType & 2:
            raise ValueError("Restricted font.")
        return font
    if data.startswith(b"AutoCAD-86 bigfont 1.0"):
        return BigFont(data)
    face = shx_load(data)
    if face.embed == FontEmbedding.DISALLOWED or not face.is_font:
        raise ValueError("Unsupported font.")
    return face


def outline(face, char: str) -> tuple[SvgGlyph, float]:
    """提取单个字形及前进距离，拒绝缺字占位框和退化路径。"""
    filled = isinstance(face, TTFont)
    if filled:
        name = face.getBestCmap()[ord(char)]
        glyphs = face.getGlyphSet()
        pen = PathPen(glyphs)
        glyphs[name].draw(pen)
        path = pen.path.to_path()
        height = getattr(face.get("OS/2"), "sCapHeight", 0) or face["head"].unitsPerEm
        advance = face["hmtx"][name][0] / height
    else:
        is_big = isinstance(face, BigFont)
        dual = is_big and face.dual
        if isinstance(face, BigFont):
            face, code = face.lookup(char)
        else:
            code = ord(char)
        if code not in face.shapes:
            raise ValueError("Missing shape.")
        renderer = StrokeRenderer(face, dual)
        renderer.render(code)
        path = renderer.p
        height = face.cap_height * renderer.grid_scale
        advance = path.end.x / height
        # 只有标记而没有收笔子形的字体没有前进指令，按完整字格前进。
        if (dual and 0x8F not in face.shapes) or advance <= 0:
            advance = 1.0
    if not path or len(path) > 4096 or not math.isfinite(advance):
        raise ValueError("Invalid glyph geometry.")
    commands = {Command.LINE_TO: "L", Command.CURVE3_TO: "Q ", Command.CURVE4_TO: "C  ", Command.MOVE_TO: "M"}
    codes = "M" + "".join(commands[item.type] for item in path)
    coords = []
    for point in path.control_vertices():
        x, y = point.x / height, point.y / height
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("Invalid glyph coordinate.")
        coords.append(f"{x:.6g},{y:.6g}")
    return SvgGlyph(path="".join(k + p for k, p in zip(codes, coords, strict=True)), filled=filled), advance
