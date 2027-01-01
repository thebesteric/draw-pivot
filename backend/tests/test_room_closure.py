"""验证墙柱、边框和门洞侧壁在有证据及证据不足时的不同处理。"""

from dataclasses import replace

import pytest

from backend.adapters.cad.room import RoomIndex
from backend.domain.cad import Bounds
from backend.domain.room import RoomPoint, Wall
from backend.domain.room_batch import BatchRequest, scan_rooms
from backend.domain.room_openings import Symbol
from backend.domain.room_recognition import Evidence, analyze
from backend.domain.room_search import search_room
from backend.schemas.cad import SvgEntity
from backend.tests.test_room_geometry import drawing, selection
from backend.tests.test_room_search import DIGEST, contour, pick


def shell(width=1600):
    """底墙从横坐标 1000 处断开，完整外框净面积二十平方米。"""
    return contour([(1000, 0), (0, 0), (0, 4000), (5000, 4000), (5000, 0), (1000 + width, 0)])


def column_index(layer="A-COLUMN", style=0):
    """一根矩形柱越过墙线向室内凸出 200 毫米。"""
    preview = drawing()
    preview.entities.clear()
    for w in shell(600):
        a, b = w.start, w.end
        preview.entities.append(
            SvgEntity(
                id=w.source,
                handle=w.source,
                kind="LINE",
                layer="WALL",
                style_id=0,
                path=f"M{a[0]},{a[1]} {b[0]},{b[1]}",
                bounds=Bounds(min=tuple(map(min, zip(a, b))), max=tuple(map(max, zip(a, b)))),
            )
        )
    preview.entities.append(
        SvgEntity(
            id="C",
            handle="C",
            kind="LWPOLYLINE",
            layer=layer,
            style_id=style,
            path="M1000,-400 1600,-400 1600,200 1000,200 1000,-400",
            bounds=Bounds(min=(1000, -400), max=(1600, 200)),
        )
    )
    return RoomIndex(preview)


def test_column_contour_and_exclusion():
    """沿柱的真实内侧转折，点选、框选、批量和保存一致，排除后必须恢复缺口。"""
    index = column_index()
    scope = selection()
    ev = index.collect(scope)
    result = analyze(scope, ev)
    assert result.area_mm2 == 19_880_000 and result.rules_version == "room-6"
    assert [(i.code, i.sources) for i in result.issues] == [("COLUMN", ["C"])]
    assert len(ev.walls) == 5 and sum("C" in edge for edge in result.edge_sources) == 3
    request = RoomPoint(sha256=DIGEST, unit="mm", point=(3000, 2000))
    assert search_room(request, index.collect).area_mm2 == result.area_mm2
    batch = scan_rooms(BatchRequest(sha256=DIGEST, unit="mm"), scope.selection, index.collect, None, [])
    assert len(batch.items) == 1 and batch.items[0].checks == ["COLUMN"]
    result.shape.name = "带柱房间"
    assert analyze(scope, index.collect(scope), result.shape).issues == result.issues
    request.excluded_sources = ["C"]
    excluded = search_room(request, index.collect)
    assert not excluded.shape.boundary and len(excluded.excluded_walls) == 4
    assert analyze(scope, ev).area_mm2 == 19_880_000


@pytest.mark.parametrize("case", ["hidden", "furniture", "one", "unscaled", "offset"])
def test_invalid_column(case):
    """缺少两个真实接触位置、不可见或未标定时不把构件当墙。"""
    scope = selection()
    index = column_index("家具-COLUMN" if case == "furniture" else "结构柱", int(case == "hidden"))
    ev = index.collect(scope)
    if case == "unscaled":
        scope.unit = None
    if case in ("one", "offset"):
        ev.walls[-1].end = (1700 if case == "one" else 1600.02, 0)
        assert not ev.columns[0].connected_edges(ev.walls, 1)
    assert not analyze(scope, ev).shape.boundary


def frame():
    """双扇防火门的开启弧各自缩进 40 毫米，必须联同外端框线验证。"""
    return [Symbol("door", Bounds(min=(x, -50), max=(x, 730)), f"F/{i}", layer="DOOR_FIRE", primitive="LINE") for i, x in enumerate((1000, 2600))] + [
        Symbol("door", Bounds(min=(x, -50), max=(x + 760, 730)), f"F/{i + 2}", layer="DOOR_FIRE", primitive="ARC") for i, x in enumerate((1040, 1800))
    ]


def test_frame_and_sources():
    """同块两端和弧线连续时只生成一处门洞，并能重建所有来源。"""
    ev = Evidence(walls=shell(), symbols=frame())
    result = pick(ev, (2500, 2000))
    assert result.area_mm2 == 20_000_000 and len(result.shape.openings) == 1
    assert result.opening_sources == [["F/0", "F/1", "F/2", "F/3"]]
    assert result.issues[0].code == "FRAME" and result.issues[0].width_mm == 1600
    result.shape.name = "电梯间"
    saved = analyze(result.scope, ev, result.shape)
    assert saved.opening_sources == result.opening_sources and saved.issues == result.issues


@pytest.mark.parametrize("case", ["missing", "arc_gap", "block", "conflict", "unit"])
def test_frame_refusal(case):
    """不完整、跨块、门窗相互矛盾的证据不能跨过洞口。"""
    parts = frame()
    if case == "missing":
        parts.pop(0)
    if case == "arc_gap":
        parts[-1] = replace(parts[-1], bounds=Bounds(min=(1810, -50), max=(2560, 730)))
    if case == "block":
        parts[1] = replace(parts[1], source="G/1")
    if case == "conflict":
        parts.append(Symbol("window", Bounds(min=(1000, 0), max=(2600, 0)), "X"))
    scope = selection()
    if case == "unit":
        scope.unit = None
    assert not analyze(scope, Evidence(walls=shell(), symbols=parts)).shape.boundary


def double_wall():
    """两道墙面厚 200 毫米，单扇门的铰点只画在外侧。"""
    walls = shell(900) + [
        Wall(start=(0, -200), end=(1000, -200), source="outer-left"),
        Wall(start=(1900, -200), end=(5000, -200), source="outer-right"),
        Wall(start=(1000, -200), end=(1000, 0), source="j1"),
        Wall(start=(1900, -200), end=(1900, 0), source="j2"),
    ]
    return Evidence(walls=walls, symbols=[Symbol("door", Bounds(min=(1000, -200), max=(1900, 700)), "swing", hinge=(1000, -200))])


def test_reveal_net_area():
    """内侧洞口沿两端墙垛确认，净面积不应包含门槛的 0.18 平方米。"""
    ev = double_wall()
    result = pick(ev, (2500, 2000))
    assert result.area_mm2 == 20_000_000 and result.opening_sources == [["swing"]]
    assert [(i.code, i.width_mm, i.sources) for i in result.issues] == [("REVEAL", 900, ["j1", "j2", "swing"])]
    ev.walls.pop()
    assert not pick(ev, (2500, 2000)).shape.boundary


def test_glazing_projection():
    """同块窗框线可有重复搭接，跨块或真实缺口不可补线。"""
    ev = Evidence(
        walls=shell(),
        symbols=[Symbol("window", Bounds(min=(a, 0), max=(b, 0)), key, primitive="LINE") for a, b, key in [(1000, 1900, "W/1"), (1800, 2600, "W/2")]],
    )
    result = pick(ev, (2500, 2000))
    assert result.opening_sources == [["W/1", "W/2"]] and result.issues[0].code == "GLAZING"
    ev.symbols[1] = replace(ev.symbols[1], source="other/2")
    assert not pick(ev, (2500, 2000)).shape.boundary
    ev.symbols[1] = replace(ev.symbols[1], source="W/2", bounds=Bounds(min=(1902, 0), max=(2600, 0)))
    assert not pick(ev, (2500, 2000)).shape.boundary


def test_no_remote_gap():
    """扩大搜索半径仍不能把另一个远处平面的墙缝报为当前定位点的疑点。"""
    ev = Evidence(walls=shell())
    output = pick(ev, (18500, 15000))
    assert "POINT_SEARCH_LIMIT" in output.notices and not output.issues


def test_multiple_names_with_partial_partition():
    """外框闭合而隔墙悬空时，同时保留几何和标注线索，禁止自动认定房名或面积。"""
    ev = Evidence(
        walls=shell() + [Wall(start=(1000, 0), end=(2600, 0), source="close"), Wall(start=(2500, 0), end=(2500, 3000), source="partition")],
        labels=[("主卧", (1500, 2000), "A"), ("卫生间", (4000, 2000), "B")],
    )
    result = pick(ev, (1500, 2000))
    assert result.area_mm2 is None and result.issues[0].code == "PARTITION"
    assert [(i.label, i.sources) for i in result.issues if i.code == "LABELS"] == [("主卧", ["A"]), ("卫生间", ["B"])]
    batch = scan_rooms(BatchRequest(sha256=DIGEST, unit="mm"), selection().selection, lambda _: ev, None, [])
    assert batch.items[0].label_hints == ["主卧", "卫生间"] and batch.items[0].name == ""
