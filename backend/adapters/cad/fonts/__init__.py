"""单次预览内注册可信字体，共享字形缓存，失败时保留可搜索的原文。"""

import hashlib
from pathlib import Path
from struct import error as StructError

from ezdxf.fonts.shapefile import ShapeFileException
from fontTools.ttLib import TTLibError

from backend.domain.cad import FontStyle
from backend.schemas.cad import SvgGlyph
from backend.schemas.fonts import FontDependency

from .outlines import load_face, outline

FONT_ERRORS = (
    ShapeFileException,
    TTLibError,
    StructError,
    OSError,
    ValueError,
    LookupError,
    ArithmeticError,
    AssertionError,
    TypeError,
    AttributeError,
    RecursionError,
    EOFError,
)


class FontRegistry:
    """限制字体来源、字形总大小和文字节点数，按需加载字体。"""

    def __init__(self, folder: Path | dict | None):
        """只登记指定目录的直接文件，图纸提供的字符串永远不用作文件路径。"""
        self.files = {}
        self.faces = {}
        self.cache = {}
        self.glyphs: list[SvgGlyph] = []
        self.runs: dict[str, list[tuple[int, float, float]]] = {}
        self.usage: dict[str, tuple[int, int, int]] = {}
        self.substitutions: dict[str, str] = {}
        self.remaining_bytes = 2 * 1024 * 1024
        self.remaining_chars = 30000
        self.remaining_fonts = 64 * 1024 * 1024
        self.digests = {}
        self.public_names = {}
        self.scopes = {}
        self.disabled = set()
        self.status = {}
        self.required: dict[str, FontDependency] = {}
        if isinstance(folder, dict):
            # 数据库文件名与物理文件名分离，显式停用记录不能再被目录扫描重新加入。
            for name, entry in folder.items():
                if not entry:
                    self.disabled.update((name, Path(name).stem))
                    continue
                path, digest, *scope = entry
                file = Path(path)
                self.scopes[name] = scope[0] if scope else "SYSTEM"
                self.scopes.setdefault(Path(name).stem, self.scopes[name])
                self.digests[file] = digest
                self.public_names[file] = name
                self.files[name] = file
                self.files.setdefault(Path(name).stem, file)
            return
        if folder is None or not folder.is_dir():
            return
        try:
            for file in sorted(folder.iterdir()):
                if file.suffix.lower() not in {".shx", ".ttf", ".ttc", ".otf"}:
                    continue
                if file.is_symlink() or not file.is_file() or file.resolve().parent != folder.resolve():
                    continue
                self.files[file.name.casefold()] = file
                self.files.setdefault(file.stem.casefold(), file)
        except OSError:
            self.files.clear()

    def _load(self, file: Path) -> None:
        """校验登记摘要再加载，区分资源限制和内容异常。"""
        if file in self.faces:
            return
        self.faces[file] = None
        self.status[file] = "invalid"
        try:
            if not file.is_file() or file.resolve() != file.absolute():
                return
            size = file.stat().st_size
            if size > min(32 * 1024 * 1024, self.remaining_fonts):
                self.status[file] = "limit"
                return
            self.remaining_fonts -= size
            data = file.read_bytes()
            if file in self.digests and hashlib.sha256(data).hexdigest() != self.digests[file]:
                return
            self.faces[file] = load_face(file, data)
            self.status[file] = "available"
        except FONT_ERRORS:
            return

    def _glyph(self, file: Path, char: str) -> tuple[int, float] | None:
        """缓存成功和失败结果，损坏的外部字体仅影响自身的显示。"""
        key = file, char
        if key in self.cache:
            return self.cache[key]
        if self.remaining_bytes <= 0 or len(self.cache) >= 8192:
            return None
        self.cache[key] = None
        try:
            self._load(file)
            if self.faces[file] is None:
                return None
            shape, advance = outline(self.faces[file], char)
        except FONT_ERRORS:
            # 两种解析器的坏字形异常并不统一，保留普通文字作为逐段回退。
            return None
        if len(shape.path) > self.remaining_bytes:
            return None
        self.remaining_bytes -= len(shape.path)
        self.cache[key] = len(self.glyphs), advance
        self.glyphs.append(shape)
        return self.cache[key]

    def dependencies(self) -> list[FontDependency]:
        """将需要处理的字体排在前面，同一字体的不同大小写合并。"""
        return sorted(self.required.values(), key=lambda item: (item.status == "available", item.name.casefold()))

    def layout(self, key: str, text: str, font: FontStyle) -> None:
        """即使纯英文没有用到大字体，也登记样式所需的完整依赖。"""
        self._layout(key, text, font)
        names = font.source.split(" / ")
        for index, name in enumerate(dict.fromkeys(names)):
            alias = name.casefold()
            item = self.required.get(alias)
            if item is None:
                item = self.required[alias] = FontDependency(name=name, status="missing")
            item.references += 1
            file = self.files.get(alias)
            if file:
                self._load(file)
                item.scope_type = self.scopes.get(alias, "SYSTEM")
                if item.status != "partial":
                    item.status = self.status[file]
                if item.status in ("available", "partial") and (key not in self.runs or key in self.substitutions):
                    # 只展示实际试绘失败的字符，未检查的字符和同组其他字体不能推断为缺字。
                    for char in text:
                        if len(item.missing_samples) >= 8:
                            break
                        if (
                            not char.isspace()
                            and (len(names) == 1 or (ord(char) > 127) == bool(index))
                            and (file, char) in self.cache
                            and self.cache[file, char] is None
                            and char not in item.missing_samples
                        ):
                            item.status = "partial"
                            item.missing_samples.append(char)
            elif alias in self.disabled:
                item.status = "disabled"
            if key not in self.runs:
                item.browser_count += 1
            substitute = self.substitutions.get(key)
            if substitute and substitute not in item.substitutes:
                item.substitutes.append(substitute)

    def _layout(self, key: str, text: str, font: FontStyle) -> None:
        """整段文字使用同一套度量，缺少任意字形时回退，避免混排导致错位。"""
        original, substitute, browser = self.usage.get(font.source, (0, 0, 0))
        self.usage[font.source] = original, substitute, browser + 1
        if not self.files or len(text) > min(self.remaining_chars, 4096):
            return
        names = font.source.casefold().split(" / ")
        primary = self.files.get(names[0])
        secondary = self.files.get(names[-1])
        run = self._position(text, font, primary, secondary)
        if run:
            self.usage[font.source] = original + 1, substitute, browser
        else:
            # 优先选取与原样式对应的矢量字体，缺字时再尝试通用中文字体。
            preferred = {
                "fang": "simfang",
                "hei": "simhei",
                "sans": "msyh",
                "kai": "simkai",
                "song": "simsun",
                "arial": "arial",
            }[font.family]
            for name in dict.fromkeys((preferred, "simsun", "msyh")):
                file = self.files.get(name)
                if not file or file.suffix.lower() == ".shx" or (primary == secondary == file):
                    continue
                run = self._position(text, font, file, file)
                if run:
                    self.substitutions[key] = self.public_names.get(file, file.name)
                    self.usage[font.source] = original, substitute + 1, browser
                    break
        if run:
            self.runs[key] = run
            self.remaining_chars -= len(run)

    def _position(self, text: str, font: FontStyle, primary: Path | None, secondary: Path | None) -> list[tuple[int, float, float]] | None:
        """按字体的前进距离排版，保持行距、对齐方式和原始插入点。"""
        lines = text.split("\n")
        if font.vertical:
            return self._columns(lines, font, primary, secondary)
        top = {"alphabetic": 0, "central": -0.5, "text-before-edge": -1, "text-after-edge": 0}[font.baseline]
        if font.baseline in ("central", "text-after-edge"):
            top += (len(lines) - 1) * (0.625 if font.baseline == "central" else 1.25)
        run = []
        for row, line in enumerate(lines):
            x = 0.0
            items = []
            for char in line:
                if char.isspace():
                    x += 1.0 if char == "　" else 0.5
                    continue
                file = secondary if ord(char) > 127 else primary
                glyph = self._glyph(file, char) if file else None
                if not glyph:
                    return None
                index, advance = glyph
                items.append((index, x))
                x += advance
            shift = {"start": 0.0, "middle": x / 2, "end": x}[font.anchor]
            run.extend((i, round(pos - shift, 6), top - row * 1.25) for i, pos in items)
        return run

    def _columns(self, lines: list[str], font: FontStyle, primary: Path | None, secondary: Path | None) -> list[tuple[int, float, float]] | None:
        """竖排逐字向下、换行向左，以整组字格计算附着点，缺字时整段交给浏览器。"""
        width = 1 + (len(lines) - 1) * 1.25
        height = max(map(len, lines))
        left = {"start": 0, "middle": -width / 2, "end": -width}[font.anchor]
        top = {"alphabetic": 0, "central": height / 2 - 1, "text-before-edge": -1, "text-after-edge": height - 1}[font.baseline]
        result = []
        for col, line in enumerate(lines):
            for row, char in enumerate(line):
                if char.isspace():
                    continue
                file = secondary if ord(char) > 127 else primary
                glyph = self._glyph(file, char) if file else None
                if glyph is None:
                    return None
                index, advance = glyph
                x = left + (len(lines) - col - 1) * 1.25 + (1 - advance) / 2
                result.append((index, round(x, 6), top - row))
        return result
