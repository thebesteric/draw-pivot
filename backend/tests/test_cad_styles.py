"""验证图层继承、原始画笔、中文字体和预览显隐边界。"""

import ezdxf
import pytest
from ezdxf.enums import TextEntityAlignment

from backend.adapters.cad.adapter import LibreDwgAdapter


def render(doc, tmp_path, include_hidden=True):
    """通过真实交换文件走预览解析链，保留符号表和嵌套参照。"""
    path = tmp_path / "sample.dxf"
    doc.saveas(path)
    adapter = LibreDwgAdapter(path, "AC1032", include_hidden=include_hidden)
    return adapter.render_preview(adapter.extract("file", None), "Model")


def test_pen_and_dedup(tmp_path):
    """真彩色优先，随层线宽和全局、实体线型比例均参与最终样式。"""
    doc = ezdxf.new()
    doc.header["$LTSCALE"] = 2
    doc.linetypes.add("dash_custom", pattern=[6, 4, -2])
    layer = doc.layers.add("Walls", color=1, linetype="dash_custom", lineweight=50)
    layer.rgb = (12, 34, 56)
    space = doc.modelspace()
    for y in (0, 1):
        space.add_line((0, y), (10, y), dxfattribs={"layer": "WALLS", "ltscale": 3})
    line = space.add_line((0, 2), (10, 2), dxfattribs={"layer": "Walls", "color": 3, "lineweight": 0})
    line.rgb = (10, 20, 30)
    result = render(doc, tmp_path)
    assert len(result.styles) == 2
    assert [e.style_id for e in result.entities] == [0, 0, 1]
    wall, custom = result.styles
    assert wall.layers == ("Walls",)
    assert wall.color.lower() == "#0c2238" and wall.weight_mm == 0.5
    assert wall.dashes == (24, 12)
    assert custom.color.lower() == "#0a141e" and custom.weight_mm == 0
    assert custom.dashes == (8, 4)


def test_nested_pens_and_visibility(tmp_path):
    """零层跟随参照，非零层保留自身颜色并受外层冻结和关闭状态控制。"""
    doc = ezdxf.new()
    doc.linetypes.add("custom", pattern=[5, 3, -2])
    layer = doc.layers.add("Furniture", color=1, lineweight=40)
    layer.off()
    layer.lock()
    doc.layers.add("Inner", color=3).freeze()
    part = doc.blocks.new("parts")
    byblock = {"color": 0, "linetype": "BYBLOCK", "lineweight": -2}
    part.add_line((0, 0), (5, 0), dxfattribs=byblock)
    part.add_line((0, 1), (5, 1), dxfattribs={"layer": "Inner"})
    part.add_line((0, 2), (5, 2))
    group = doc.blocks.new("group")
    group.add_blockref("parts", (0, 0), dxfattribs=byblock)
    doc.modelspace().add_blockref(
        "group", (4, 5), dxfattribs={"layer": "Furniture", "color": 5, "linetype": "custom", "lineweight": 70}
    )
    result = render(doc, tmp_path)
    layers = {l.name: l for l in result.layers}
    assert layers["Furniture"].locked and layers["Furniture"].off and layers["Inner"].frozen
    by_block, inner, zero = (result.styles[e.style_id] for e in result.entities)
    assert by_block.color.lower() == "#0000ff" and by_block.dashes == (3, 2) and by_block.weight_mm == 0.7
    assert inner.layers == ("Inner", "Furniture") and inner.color.lower() == "#00ff00"
    assert zero.layers == ("Furniture",) and zero.color.lower() == "#ff0000" and zero.weight_mm == 0.4
    assert not render(doc, tmp_path, False).entities


def test_chinese_styles(tmp_path):
    """识别大字体和常用中文字体，保留文字对齐点，不向客户端透露字体目录。"""
    doc = ezdxf.new()
    shx = doc.styles.add("t1", font=r"C:\private\gbeitc.shx")
    shx.dxf.bigfont = r"C:\private\gbcbig.shx"
    doc.styles.add("t2", font="simhei.ttf")
    model = doc.modelspace()
    text = model.add_text("标高", dxfattribs={"style": "t1", "width": 0.75})
    text.set_placement((5, 7), align=TextEntityAlignment.MIDDLE_CENTER)
    text.dxf.insert = (0, 0)
    model.add_mtext("餐厅\\P平面", dxfattribs={"style": "t2", "attachment_point": 3})
    result = render(doc, tmp_path)
    assert "private" not in result.model_dump_json()
    first, second = result.entities
    assert first.bounds.min == pytest.approx((5, 7))
    font = result.styles[first.style_id].font
    assert font.family == "fang" and font.substitute and font.width == 0.75
    assert font.anchor == "middle" and font.baseline == "central"
    assert second.text == "餐厅\n平面"
    font = result.styles[second.style_id].font
    assert font.family == "hei" and font.anchor == "end" and not font.substitute
