"""使用自制字形和复杂线型验证预览，不依赖系统字体或客户图纸。"""

import math
from struct import pack

import ezdxf
import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from backend.adapters.cad.adapter import LibreDwgAdapter


def preview(doc, tmp_path):
    """经过 DXF 落盘和读取，覆盖字形目录、线型句柄和输出样式。"""
    source = tmp_path / "test.dxf"
    doc.saveas(source)
    adapter = LibreDwgAdapter(source, "AC1032", font_dir=tmp_path / "fonts")
    return adapter.render_preview(adapter.extract("test", None), "Model")


def labeled_doc():
    """构造固定字高、非零偏移与随层线型。"""
    doc = ezdxf.new()
    style = doc.styles.add("mark", font="sample.shx")
    style.dxf.height = 3
    style.dxf.width = 0.8
    doc.linetypes.add("Pipe", pattern='A,2,-0.5,["BC",mark,S=0.1,X=0.1,Y=-0.15],-1.5', length=4)
    doc.layers.add("pipe", linetype="Pipe")
    return doc


def test_line_marks(tmp_path):
    """核对横向、转角、圆弧及线型比例，标记不重复计入图元。"""
    doc = labeled_doc()
    doc.header["$LTSCALE"] = 2
    space = doc.modelspace()
    space.add_lwpolyline([(0, 0), (4, 0), (4, 7)], dxfattribs={"layer": "pipe", "ltscale": 0.5})
    space.add_arc((0, 0), 20, 0, 90, dxfattribs={"layer": "pipe"})
    result = preview(doc, tmp_path)
    first, arc = result.entities
    pen = result.styles[first.style_id]
    (label,) = pen.labels
    assert label.font.source == "sample.shx" and label.font.width == 0.8
    assert label.text == "BC" and label.height == pytest.approx(0.3)
    assert pen.dashes == (2, 2)
    marks = result.line_marks[first.id]
    assert marks[0] == pytest.approx((0, 2.6, -0.15, 0))
    assert marks[1] == pytest.approx((0, 4.15, 2.6, 90))
    _, x, y, angle = result.line_marks[arc.id][0]
    assert math.hypot(x, y) == pytest.approx(20.3, abs=0.015)
    assert angle == pytest.approx(90 + math.degrees(5 / 20), abs=1)
    assert not result.report.approximate_counts
    assert result.report.rendered_counts == {"LWPOLYLINE": 1, "ARC": 1}


def test_dense_marks_and_shape_fallback(tmp_path):
    """过密文字和未知形文件仅降级对应图元。"""
    doc = labeled_doc()
    space = doc.modelspace()
    space.add_line((0, 0), (1e9, 0), dxfattribs={"layer": "pipe"})
    space.add_line((0, 1), (4, 1), dxfattribs={"layer": "pipe"})
    result = preview(doc, tmp_path)
    assert result.report.approximate_counts == {"LINE_LABEL_LIMIT": 1}
    assert result.entities[0].id not in result.line_marks
    assert len(result.line_marks[result.entities[1].id]) == 1


def stroke_fonts(folder, dual=False):
    """组装最小 SHX 和 GBK 大字体，笔画均来自自制的折线。"""
    folder.mkdir()
    header = b"AutoCAD-86 shapes 1.0\r\n\x1a"
    info = b"Mini\x00\x0a\x02\x00\x00"
    letter = bytes([0, 1, 8, 0, 10, 8, 6, -10 & 255, 0])
    indexes = pack("<7H", 0, 65, 2, 0, len(info), 65, len(letter))
    (folder / "mini.shx").write_bytes(header + indexes + info + letter + b"EOF")
    prefix = b"AutoCAD-86 bigfont 1.0\r\n\x1a" + pack("<5H", 8, 2, 1, 0x81, 0xFE)
    gbk = "中".encode("gbk")
    if dual:
        info = info[:-1]
    char = gbk + (bytes([0, 7, 142, 1, 8, 10, 10, 7, 143, 0]) if dual else bytes([0, 1, 8, 10, 10, 0]))
    start = len(prefix) + 16
    table = pack("<HHIHHI", 0, len(info), start, int.from_bytes(gbk, "big"), len(char), start + len(info))
    (folder / "wide.shx").write_bytes(prefix + table + info + char)


@pytest.mark.parametrize("dual", [True, False])
def test_shx_and_bigfont(tmp_path, dual):
    """中西文共享字形缓存，缺字时保留整段原文，损坏的索引不能中止预览。"""
    stroke_fonts(tmp_path / "fonts", dual)
    doc = ezdxf.new()
    style = doc.styles.add("mixed", font=r"C:\outside\MINI")
    style.dxf.bigfont = "wide.shx"
    for text in ("A中A", "中", "A缺"):
        doc.modelspace().add_text(text, dxfattribs={"style": "mixed"})
    result = preview(doc, tmp_path)
    first, second, third = result.entities
    assert result.font_usage == {"MINI / wide.shx": (2, 0, 1)}
    assert len(result.glyphs) == 2 and not result.glyphs[1].filled
    assert result.runs[first.id] == [(0, 0, 0), (1, 0.6, 0), (0, 1.6, 0)]
    assert result.runs[second.id] == [(1, 0, 0)]
    assert third.id not in result.runs and third.text == "A缺"
    (tmp_path / "fonts" / "wide.shx").write_bytes(b"AutoCAD-86 bigfont 1.0\x1a\x00")
    assert not preview(doc, tmp_path).runs


def test_ttf_and_trusted_directory(tmp_path):
    """仅使用已注册的字体文件，矢量轮廓与原文同时保留。"""
    doc = ezdxf.new()
    doc.styles.add("outline", font=str(tmp_path / "sample.ttf"))
    doc.modelspace().add_text("中中", dxfattribs={"style": "outline"})
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "square"])
    builder.setupCharacterMap({ord("中"): "square"})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((1000, 0))
    pen.lineTo((500, 1000))
    pen.closePath()
    builder.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "square": pen.glyph()})
    builder.setupHorizontalMetrics({".notdef": (500, 0), "square": (1000, 0)})
    builder.setupHorizontalHeader(ascent=1000, descent=0)
    builder.setupNameTable({"familyName": "Sample", "styleName": "Regular"})
    builder.setupOS2(fsType=0)
    builder.setupPost()
    file = tmp_path / "sample.ttf"
    builder.save(file)
    assert not preview(doc, tmp_path).runs
    (tmp_path / "fonts").mkdir()
    file.rename(tmp_path / "fonts" / file.name)
    result = preview(doc, tmp_path)
    assert result.glyphs[0].filled
    assert result.runs[result.entities[0].id] == [(0, 0, 0), (0, 1, 0)]
    assert result.entities[0].text == "中中"
    (tmp_path / "fonts" / file.name).rename(tmp_path / "fonts" / "simsun.ttf")
    fallback = preview(doc, tmp_path)
    assert fallback.font_usage == {"sample.ttf": (0, 1, 0)}
    assert fallback.substitutions == {result.entities[0].id: "simsun.ttf"}
