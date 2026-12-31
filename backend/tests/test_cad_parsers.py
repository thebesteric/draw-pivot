"""用可复现的交换图形验证策略分发、重绘顺序和各类图元。"""

import ezdxf
import pytest

from backend.adapters.cad.adapter import LibreDwgAdapter
from backend.adapters.cad.registry import ParserRegistry, default_registry


def preview(doc, tmp_path, **kwargs):
    """保存后重新读取，覆盖交换文件中的图层、块定义和绘制顺序。"""
    path = tmp_path / "sample.dxf"
    doc.saveas(path)
    adapter = LibreDwgAdapter(path, "AC1032", **kwargs)
    return adapter.render_preview(adapter.extract("sample", None), "Model")


def test_registry_extension(tmp_path):
    """新策略可以独立注入，重复绑定必须显式失败。"""

    class CustomParser:
        """测试用无限线解析器，仅展示参考点。"""

        kinds = ("XLINE",)

        def parse(self, obj, ctx):
            """保留传入对象句柄和坐标。"""
            p = obj.dxf.start
            return ctx.geometry([(p.x, p.y)])

    custom = CustomParser()
    with pytest.raises(ValueError, match="Duplicate CAD parser"):
        ParserRegistry([custom, custom])
    assert default_registry().get("XLINE") is None
    doc = ezdxf.new()
    doc.modelspace().add_xline((7, 8), (1, 0))
    result = preview(doc, tmp_path, registry=ParserRegistry([custom]))
    assert result.entities[0].bounds.min == (7, 8)


@pytest.mark.parametrize("style,loops", [(0, 3), (1, 2), (2, 1)])
def test_hatch_islands(tmp_path, style, loops):
    """默认、外层和忽略孤岛三种规则对应不同的复合路径。"""
    doc = ezdxf.new()
    hatch = doc.modelspace().add_hatch()
    hatch.dxf.hatch_style = style
    for inset, flags in [(0, 1), (2, 16), (4, 0)]:
        a, b = inset, 10 - inset
        hatch.paths.add_polyline_path([(a, a), (b, a), (b, b), (a, b)], is_closed=True, flags=flags)
    result = preview(doc, tmp_path)
    assert result.entities[0].path.count("M") == loops
    assert result.entities[0].bounds.max == (10, 10)
    assert not result.patterns


def test_hatch_pattern_and_gradient(tmp_path):
    """检验图案线对内部孔洞的裁剪和渐变色端点坐标。"""
    doc = ezdxf.new()
    pattern = doc.modelspace().add_hatch()
    # 明确使用嵌套孤岛规则，外层模式会按设计忽略普通内环。
    pattern.set_pattern_fill("CUSTOM", style=0, definition=[(0, (0, 0.5), (0, 1), [])])
    pattern.paths.add_polyline_path([(0, 0), (10, 0), (10, 10), (0, 10)], is_closed=True)
    pattern.paths.add_polyline_path([(2, 2), (8, 2), (8, 8), (2, 8)], is_closed=True, flags=0)
    gradient = doc.modelspace().add_hatch()
    gradient.set_gradient(color1=(255, 0, 0), color2=(0, 0, 255), rotation=90)
    gradient.paths.add_polyline_path([(0, 0), (10, 0), (10, 10), (0, 10)], is_closed=True)
    result = preview(doc, tmp_path)
    path = result.patterns[pattern.dxf.handle]
    assert path.count("M") == 16
    assert "M0,4.5L2,4.5" in path and "M8,4.5L10,4.5" in path
    colors = result.gradients[gradient.dxf.handle]
    assert colors.first.lower() == "#ff0000" and colors.last.lower() == "#0000ff"
    assert colors.start == pytest.approx((5, 0))
    assert colors.end == pytest.approx((5, 10))
    # 图案线预算不足时保留轮廓并报告，不伪装成实心填充。
    reduced = preview(doc, tmp_path, max_points=20)
    assert reduced.patterns[pattern.dxf.handle] == ""
    assert reduced.report.approximate_counts == {"PATTERN_OUTLINE": 1}


def test_wipeout_order(tmp_path):
    """遮罩应覆盖先绘制的文字，保留后绘制的线，不能把文字统一置顶。"""
    doc = ezdxf.new()
    model = doc.modelspace()
    line = model.add_line((0, 2), (10, 2))
    wipeout = model.add_wipeout([(1, 1), (9, 1), (9, 9), (1, 9)])
    label = model.add_text("A")
    model.set_redraw_order({label.dxf.handle: "1", wipeout.dxf.handle: "2", line.dxf.handle: "3"})
    result = preview(doc, tmp_path)
    assert [e.kind for e in result.entities] == ["TEXT", "WIPEOUT", "LINE"]
    assert result.entities[1].bounds.min == pytest.approx((1, 1))
    assert result.entities[1].bounds.max == pytest.approx((9, 9))


def test_attribute_only_block_and_array(tmp_path):
    """验证纯属性块、不可见属性、空值和阵列偏移，父阵列不能重复显示属性。"""
    doc = ezdxf.new()
    block = doc.blocks.new("label")
    for name in ("name", "empty", "hidden"):
        block.add_attdef(name, (0, 0))
    ref = doc.modelspace().add_blockref("label", (10, 20), dxfattribs={"column_count": 2, "column_spacing": 50})
    ref.add_attrib("name", "A", (10, 20))
    ref.add_attrib("empty", " ", (10, 20))
    ref.add_attrib("hidden", "B", (10, 20)).is_invisible = True
    result = preview(doc, tmp_path)
    assert [e.bounds.min for e in result.entities] == [(10, 20), (60, 20)]
    assert result.report.ignored_counts == {"EMPTY_ATTRIBUTE": 2, "INVISIBLE_ATTRIBUTE": 2}
    assert not result.report.failed_counts


def test_constant_attribute_fallback(tmp_path):
    """只有常量定义时也应显示，实例值存在时不可重复输出默认值。"""
    doc = ezdxf.new()
    block = doc.blocks.new("tag")
    block.add_attdef("id", (1, 2), text="constant", dxfattribs={"flags": 2})
    doc.modelspace().add_blockref("tag", (10, 20))
    ref = doc.modelspace().add_blockref("tag", (40, 20))
    ref.add_attrib("id", "instance", (41, 22))
    result = preview(doc, tmp_path)
    assert [(e.text, e.bounds.min) for e in result.entities] == [("constant", (11, 22)), ("instance", (41, 22))]
    assert not result.report.failed_counts


def test_point_modes(tmp_path):
    """固定大小十字点保留图层，明确隐藏的点不视为解析失败。"""
    doc = ezdxf.new()
    doc.header["$PDMODE"] = 2
    doc.header["$PDSIZE"] = 4
    doc.modelspace().add_point((10, 10), dxfattribs={"layer": "Defpoints"})
    result = preview(doc, tmp_path)
    assert result.entities[0].layer == "Defpoints"
    # ezdxf 十字点的每条臂从中心延伸一个 PDSIZE。
    assert result.entities[0].bounds.min == (6, 6)
    assert result.entities[0].bounds.max == (14, 14)
    doc.header["$PDMODE"] = 1
    hidden = preview(doc, tmp_path)
    assert not hidden.entities and not hidden.report.failed_counts
    assert hidden.report.ignored_counts == {"HIDDEN_POINT": 1}
