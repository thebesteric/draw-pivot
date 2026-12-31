"""由隔离进程检查候选字体能否解析，禁止写入字体目录。"""

import sys
from pathlib import Path

from ezdxf.fonts.shapefile import ShapeFile
from fontTools.ttLib import TTFont

from .bigfont import BigFont
from .outlines import load_face, outline


def main() -> None:
    """以可绘制的非空字形为通过条件，损坏或受限字体返回非零退出码。"""
    file, output = map(Path, sys.argv[1:])
    face = load_face(file)
    if isinstance(face, BigFont):
        chars = (chr_ for chr_ in "中图汉一国文字" if int.from_bytes(chr_.encode("gbk"), "big") in face.records)
    elif isinstance(face, ShapeFile):
        chars = (chr(code) for code in sorted(face.shapes) if 32 < code <= 0x10FFFF)
    elif isinstance(face, TTFont):
        chars = (chr(code) for code in sorted(face.getBestCmap()) if 32 < code <= 0x10FFFF)
    else:
        raise TypeError("Unknown font format.")
    for i, char in enumerate(chars):
        if i >= 64:
            break
        try:
            outline(face, char)
        except (ValueError, LookupError, ArithmeticError):
            continue
        output.write_bytes(b"ok")
        return
    raise ValueError("No drawable glyph found.")


if __name__ == "__main__":
    main()
