"""用可复现的 DXF 和自制字体核对预览精度，不依赖客户原图或外部字体。"""

import math
import re

import ezdxf
import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from backend.tests.test_cad_labels import preview, stroke_fonts


def test_vertical_columns_and_rotation(tmp_path):
    """区分竖向书写、双列附着和旋转的横排尺寸标注，缺字时保留原文。"""
    stroke_fonts(tmp_path / "fonts")
    doc = ezdxf.new()
    style = doc.styles.add("mixed", font="mini.shx")
    style.dxf.bigfont = "wide.shx"
    style.dxf.width = 0.8
    style.dxf.flags = 4
    model = doc.modelspace()
    model.add_text("中中", dxfattribs={"style": "mixed", "insert": (9, 5), "height": 3})
    model.add_mtext(r"中中\P中", dxfattribs={"style": "mixed", "flow_direction": 3, "attachment_point": 3})
    model.add_mtext("AA", dxfattribs={"style": "mixed", "flow_direction": 1, "attachment_point": 5, "width": 50, "rotation": 90})
    model.add_text("中缺", dxfattribs={"style": "mixed"})
    data = preview(doc, tmp_path)
    single, columns, rotated, missing = data.entities
    assert data.styles[single.style_id].font.vertical and single.bounds.min == (9, 5)
    assert [(x, y) for _, x, y in data.runs[single.id]] == [(0, 0), (0, -1)]
    assert [(x, y) for _, x, y in data.runs[columns.id]] == [(-1, -1), (-1, -2), (-2.25, -1)]
    font = data.styles[rotated.style_id].font
    assert not font.vertical and font.width == 0.8 and rotated.angle == pytest.approx(90)
    assert [(x, y) for _, x, y in data.runs[rotated.id]] == [(-0.6, -0.5), (0, -0.5)]
    assert missing.id not in data.runs and missing.text == "中缺"
    assert {f.name: f.missing_samples for f in data.font_dependencies} == {"mini.shx": [], "wide.shx": ["缺"]}
    assert data.report.approximate_counts == {"VERTICAL_TEXT": 3}


def test_compound_glyph(tmp_path):
    """自制组合字由两个平移部件构成，检查两个独立轮廓及连续字符前进距离。"""
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    part = TTGlyphPen(None)
    part.moveTo((0, 0))
    part.lineTo((250, 0))
    part.lineTo((125, 800))
    part.closePath()
    glyphs = {".notdef": TTGlyphPen(None).glyph(), "part": part.glyph()}
    composite = TTGlyphPen(glyphs)
    for offset in (0, 500):
        composite.addComponent("part", (1, 0, 0, 1, offset, 0))
    glyphs["compound"] = composite.glyph()
    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder(list(glyphs))
    builder.setupCharacterMap({ord("林"): "compound"})
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics({name: (1000, 0) for name in glyphs})
    builder.setupHorizontalHeader(ascent=1000, descent=0)
    builder.setupNameTable({"familyName": "Fixture", "styleName": "Regular"})
    builder.setupOS2(fsType=0)
    builder.setupPost()
    builder.save(fonts / "fixture.ttf")
    doc = ezdxf.new()
    doc.styles.add("test", font="fixture.ttf")
    doc.modelspace().add_text("林林", dxfattribs={"style": "test"})
    result = preview(doc, tmp_path)
    assert result.runs[result.entities[0].id] == [(0, 0, 0), (0, 1, 0)]
    assert result.glyphs[0].path.count("M") == 2 and "M0.5,0" in result.glyphs[0].path


def test_degenerate_hatch(tmp_path):
    """宽或高为零的填充应标注并保留来源，不能伪造有面积的图形。"""
    doc = ezdxf.new()
    hatch = doc.modelspace().add_hatch()
    hatch.paths.add_polyline_path([(0, 3), (10, 3), (0, 3)], is_closed=True)
    data = preview(doc, tmp_path)
    assert data.patterns[hatch.dxf.handle] == ""
    assert data.report.approximate_counts == {"DEGENERATE_HATCH": 1}
    assert data.report.objects[0].path == hatch.dxf.handle


def test_curves_and_short_segments(tmp_path):
    """以解析方程核查圆弧和椭圆的 SVG 三次曲线误差，保留大坐标上的亚毫米短线。"""
    doc = ezdxf.new()
    model = doc.modelspace()
    model.add_line((500000, 200000), (500000.125, 200000))
    model.add_arc((0, 0), 1000, 0, 90)
    model.add_ellipse((0, 0), (1000, 0), ratio=0.5)
    result = preview(doc, tmp_path)
    line, arc, ellipse = result.entities
    assert line.path == "M500000,200000 500000.125,200000"
    for entity, ratio in ((arc, 1), (ellipse, 0.5)):
        # 控制点不在原曲线上，必须检查实际贝塞尔曲线采样位置。
        coords = [tuple(map(float, xy.split(","))) for xy in re.sub("[MC]", " ", entity.path).split()]
        assert len(coords) >= 4 and (len(coords) - 1) % 3 == 0
        for i in range(0, len(coords) - 1, 3):
            for step in range(101):
                t = step / 100
                weights = [(1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t**3]
                x, y = (sum(w * v for w, v in zip(weights, axis, strict=True)) for axis in zip(*coords[i : i + 4], strict=True))
                assert abs(math.hypot(x, y / ratio) - 1000) < 0.01


@pytest.mark.parametrize("rotation,scale,expected", [(270, 1, (0, -10)), (90, -1, (0, -10)), (0, -2, (-20, 0))])
def test_gradient_in_nested_block(tmp_path, rotation, scale, expected):
    """块参照旋转和镜像后，渐变的暗端、亮端跟随局部坐标轴，内层平移不重复应用。"""
    doc = ezdxf.new()
    tile = doc.blocks.new("tile")
    hatch = tile.add_hatch()
    hatch.set_gradient(color1=(0, 127, 0), color2=(0, 204, 0))
    hatch.paths.add_polyline_path([(0, 0), (10, 0), (10, 4), (0, 4)], is_closed=True)
    group = doc.blocks.new("group")
    group.add_blockref("tile", (1, 2))
    top = doc.modelspace().add_blockref("group", (80, 50), dxfattribs={"rotation": rotation, "xscale": scale})
    result = preview(doc, tmp_path)
    gradient = result.gradients[top.dxf.handle + "/1/1"]
    assert gradient.start == pytest.approx(tuple(top.matrix44().transform((1, 4, 0)))[:2])
    assert tuple(b - a for a, b in zip(gradient.start, gradient.end, strict=True)) == pytest.approx(expected)
    assert (gradient.first.lower(), gradient.last.lower()) == ("#007f00", "#00cc00")


def test_gradient_projection_and_stretch(tmp_path):
    """斜向色带只覆盖三角形实际投影，非等比拉伸时保持原来的等色线。"""
    doc = ezdxf.new()
    tile = doc.blocks.new("triangle")
    hatch = tile.add_hatch()
    hatch.set_gradient(rotation=45)
    hatch.paths.add_polyline_path([(0, 0), (10, 0), (0, 10)], is_closed=True)
    doc.modelspace().add_blockref("triangle", (0, 0), dxfattribs={"xscale": 2})
    result = preview(doc, tmp_path)
    (gradient,) = result.gradients.values()
    dx, dy = (b - a for a, b in zip(gradient.start, gradient.end, strict=True))
    # 亮端应同时经过拉伸后三角形的两个非原点顶点。
    assert (dx, dy) == pytest.approx((4, 8))
    assert gradient.start[0] * dx + gradient.start[1] * dy == pytest.approx(0)


def test_nearly_vertical_hatch_hole_at_large_coordinates(tmp_path):
    """竖向图案穿过孔洞时，极小的横向舍入误差不能导致跨孔连线。"""
    doc = ezdxf.new()
    hatch = doc.modelspace().add_hatch()
    hatch.set_pattern_fill("CUSTOM", style=0, definition=[(90, (0, 0), (-150, 0), [])])
    for a, b, flags in [(0, 2000, 1), (400, 1600, 0)]:
        hatch.paths.add_polyline_path([(390000 + x, 20000 + y) for x, y in [(a, a), (b, a), (b, b), (a, b)]], is_closed=True, flags=flags)
    result = preview(doc, tmp_path)
    path = result.patterns[hatch.dxf.handle]
    assert path
    split = 0
    for segment in path.split("M")[1:]:
        x, y, u, v = map(float, re.split("[,L]", segment))
        if 390400 < x < 391600:
            assert u == pytest.approx(x)
            assert max(y, v) <= 20400.00001 or min(y, v) >= 21599.99999
            split += 1
    assert split == 16


def test_wrapped_arc_and_large_circle(tmp_path):
    """跨过零度的圆弧按实际扫角细分，整圆在限制控制点数量的同时保留原始半径。"""
    doc = ezdxf.new()
    model = doc.modelspace()
    model.add_arc((0, 0), 1500, 350, 10)
    model.add_circle((0, 0), 1500)
    arc, circle = preview(doc, tmp_path).entities
    assert arc.path.count("C") == 1
    assert arc.bounds.min[0] == pytest.approx(1500 * math.cos(math.radians(10)))
    assert arc.bounds.max[0] == pytest.approx(1500)
    assert 4 < circle.path.count("C") <= 8
    assert circle.bounds.min == pytest.approx((-1500, -1500))
    assert circle.bounds.max == pytest.approx((1500, 1500))
