"""用已知尺寸验证非标准门窗的证据组合与异常定位。"""

import re
from itertools import pairwise

import pytest

from backend.adapters.cad.room import RoomIndex
from backend.domain.cad import Bounds
from backend.domain.room import Wall
from backend.domain.room_recognition import Evidence, Symbol, analyze
from backend.schemas.cad import SvgEntity
from backend.tests.test_room_geometry import drawing, selection
from backend.tests.test_room_search import pick


def sample(layer="0"):
    """五米乘四米的房间，双扇门净宽 1.6 米，两扇向上开启。"""
    preview = drawing()
    preview.entities.clear()

    def add(key, name, kind, path, lo, hi):
        """同时保留模型空间路径和转换后的包围盒。"""
        preview.entities.append(SvgEntity(id=key, handle=key, layer=name, style_id=0, kind=kind, bounds=Bounds(min=lo, max=hi), path=path))

    add("W", "A-PARTITION", "LWPOLYLINE", "M1000,0 0,0 0,4000 5000,4000 5000,0 2600,0", (0, 0), (5000, 4000))
    add("A", layer, "ARC", "M1800,0C1800,441.83 1441.83,800 1000,800", (1000, 0), (1800, 800))
    add("B", layer, "ARC", "M2600,800C2158.17,800 1800,441.83 1800,0", (1800, 0), (2600, 800))
    for key, x, u, v in [("C", 1000, 1800, 50), ("D", 1000, 1050, 800), ("E", 1800, 2600, 50), ("F", 2550, 2600, 800)]:
        add(key, layer, "LWPOLYLINE", f"M{x},0 {u},0 {u},{v} {x},{v} {x},0", (x, 0), (u, v))
    return preview


@pytest.mark.parametrize("layer", ["0", "平面符号", "A-DOOR"])
def test_swing_review_and_confirmation(layer):
    """整扇只生成一个洞口，手工确认时从独立索引副本重新取得六个实例。"""
    preview = sample(layer)
    before = preview.model_dump_json()
    index = RoomIndex(preview)
    scope = selection()
    result = pick(index.collect(scope), (3200, 2000))
    assert result.area_mm2 == 20_000_000
    assert len(result.shape.openings) == 1 and result.shape.openings[0].kind == "door"
    assert result.opening_sources == [list("ABCDEF")]
    assert [(i.code, i.width_mm) for i in result.issues] == [("SWING", 1600)]
    result.shape.name = "包厢"
    saved = analyze(result.scope, index.collect(result.scope), result.shape)
    assert saved.opening_sources == result.opening_sources and saved.issues == result.issues
    assert before == preview.model_dump_json()


@pytest.mark.parametrize("case", ["missing", "furniture", "hidden", "uncalibrated", "different_block", "arc"])
def test_unverified_swings_remain_open(case):
    """缺扇、错误弧向、不可用图层、无单位和无关块不能组成可用门洞。"""
    preview = sample("家具" if case == "furniture" else "0")
    scope = selection()
    if case == "missing":
        preview.entities.pop()
    if case == "hidden":
        preview.entities[-1].style_id = 1
    if case == "uncalibrated":
        scope.unit = None
    if case == "different_block":
        for i in (2, 5, 6):
            preview.entities[i].id = "other/" + preview.entities[i].id
    if case == "arc":
        preview.entities[1].path = "M1800,0C1358,0 1000,358 1000,800"
    result = analyze(scope, RoomIndex(preview).collect(scope))
    assert not result.shape.boundary and result.area_mm2 is None
    issue = result.issues[0]
    assert issue.bounds == Bounds(min=(1000, 0), max=(2600, 0))
    assert "W" in issue.sources and issue.width_mm == (None if case == "uncalibrated" else 1600)


def test_partition_glazing_and_block_layers():
    """识别隔断、窗框缩写和零层子实体的明确父层语义。"""
    preview = sample()
    preview.entities = preview.entities[:3]
    wall, a, b = preview.entities
    wall.layer = "室内隔断"
    for i, entity in enumerate([a, b]):
        entity.id = f"WIN/{i}"
        entity.kind = "LINE"
        entity.bounds = Bounds(min=(1000 + 800 * i, 0), max=(1800 + 800 * i, 0))
        entity.path = f"M{1000 + 800 * i},0 {1800 + 800 * i},0"
    preview.styles[0] = preview.styles[0].model_copy(update={"layers": ("A-GLAZ", "0")})
    scope = selection()
    evidence = RoomIndex(preview).collect(scope)
    result = analyze(scope, evidence)
    assert result.opening_sources == [["WIN/0", "WIN/1"]] and result.shape.openings[0].kind == "window"
    b.id = "OTHER/1"
    assert not analyze(scope, RoomIndex(preview).collect(scope)).shape.boundary
    b.id = "WIN/1"
    a.layer = "D-DR"
    assert analyze(scope, RoomIndex(preview).collect(scope)).issues[0].code == "CONFLICT"


def test_conflict_and_gap_location():
    """全跨度门窗证据相互冲突时报告原始实例，不能默认为门洞。"""
    scope = selection()
    ev = RoomIndex(sample("家具")).collect(scope)
    bounds = Bounds(min=(1000, 0), max=(2600, 0))
    ev.symbols = [Symbol("window", bounds, "W1"), Symbol("door", bounds, "D1")]
    failed = pick(ev, (2400, 2000))
    assert failed.area_mm2 is None and failed.issues[0].code == "CONFLICT"
    assert set(failed.issues[0].sources) == {"W", "D1", "W1"}
    ev.symbols = []
    failed = pick(ev, (2400, 2000))
    assert failed.issues[0].code == "GAP" and failed.issues[0].width_mm == 1600
    ev.walls = ev.walls[1:-1]
    assert [i.code for i in pick(ev, (2400, 2000)).issues] == ["ENDPOINT", "ENDPOINT"]


def junction(gap: float):
    """水平墙在右墙外留有延伸，垂直接头必须在水平墙内部相交。"""
    points = [(5300, 0), (0, 0), (0, 4000), (5000, 4000), (5000, gap)]
    return Evidence(walls=[Wall(start=a, end=b, source=str(i)) for i, (a, b) in enumerate(pairwise(points))])


def test_junction_distance_and_ambiguity():
    """只有已标定、唯一且不越过阈值的垂直接头才允许修正。"""
    scope = selection()
    ev = junction(0.00103)
    result = analyze(scope, ev)
    assert result.area_mm2 == 20_000_000 and result.issues[0].code == "JUNCTION"
    assert ev.walls[-1].end[1] == 0.00103
    assert not analyze(scope, junction(0.0101)).shape.boundary
    scope.unit = None
    assert not analyze(scope, ev).shape.boundary
    scope.unit = "mm"
    ev.walls.append(Wall(start=(4500, -0.005), end=(5200, -0.005), source="extra"))
    assert not analyze(scope, ev).shape.boundary


@pytest.mark.parametrize("ring", [True, False])
def test_interior_review(ring):
    """点选和框选均不得自动忽略内部墙线或扣减内环，问题可定位到原图。"""
    points = [(1200, 1600), (1600, 1600), (1600, 2100), (1200, 2100), (1200, 1600)]
    ev = junction(0)
    ev.walls.extend(Wall(start=a, end=b, source="inside/1") for a, b in pairwise(points if ring else points[:2]))
    for result in (pick(ev, (2600, 2000)), analyze(selection(), ev)):
        assert result.area_mm2 is None and not result.shape.boundary
        issue = result.issues[0]
        assert issue.code == ("INNER_RING" if ring else "PARTITION") and issue.sources == ["inside/1"]
        assert issue.bounds.min == (1200, 1600)


def test_vertical_opening_in_metres():
    """旋转并换算为米后，竖向双扇门仍按真实宽度合并，房间面积不变。"""
    preview = sample()
    for entity in preview.entities:
        lo, hi = entity.bounds.min, entity.bounds.max
        entity.bounds = Bounds(min=(lo[1] / 1000, lo[0] / 1000), max=(hi[1] / 1000, hi[0] / 1000))
        entity.path = re.sub(r"([0-9.]+),([0-9.]+)", lambda match: f"{float(match[2]) / 1000},{float(match[1]) / 1000}", entity.path)
    scope = selection()
    scope.unit = "m"
    scope.selection = Bounds(min=(-0.1, -0.1), max=(4.1, 5.1))
    result = analyze(scope, RoomIndex(preview).collect(scope))
    assert result.area_mm2 == pytest.approx(20_000_000)
    assert result.opening_sources == [list("ABCDEF")] and result.issues[0].width_mm == pytest.approx(1600)
