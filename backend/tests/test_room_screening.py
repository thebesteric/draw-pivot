"""按已知尺寸及可见构件证据核对墙带、柱体、井道和小空间的误选与漏检。"""

import pytest

from backend.adapters.cad.room import RoomIndex
from backend.domain.cad import Bounds
from backend.domain.room import RoomPoint, RoomScope, RoomShape, Wall
from backend.domain.room_batch import BatchRequest, scan_rooms
from backend.domain.room_columns import Column
from backend.domain.room_openings import Symbol
from backend.domain.room_recognition import Evidence, analyze
from backend.domain.room_search import search_room
from backend.domain.room_trial import exclusion_trial
from backend.schemas.cad import SvgEntity
from backend.tests.test_room_exclusions import furniture
from backend.tests.test_room_geometry import drawing
from backend.tests.test_room_search import DIGEST, contour, rectangle


def inspect(evidence: Evidence, width: float, height: float, unit="mm", seed=None):
    """同一组证据分别进入点选、框选和批量流程。选框预留边距，不能参与闭合。"""
    region = Bounds(min=(-1, -1), max=(width + 1, height + 1))
    scope = RoomScope(sha256=DIGEST, selection=region, unit=unit)
    point = RoomPoint(sha256=DIGEST, point=seed or (width / 2, height / 2), unit=unit)
    single = search_room(point, lambda _: evidence)
    framed = analyze(scope, evidence)
    batch = scan_rooms(BatchRequest(sha256=DIGEST, unit=unit), region, lambda _: evidence, None, [])
    assert not batch.truncated
    return single, framed, batch.items


@pytest.mark.parametrize(
    "width,height,accepted", [(200, 10000, False), (500, 2200, False), (501, 2200, True), (999, 1000, False), (1000, 1000, True)]
)
@pytest.mark.parametrize("unit,scale", [("mm", 1), ("m", 1000)])
def test_scale_limits(width, height, accepted, unit, scale):
    """长墙带不能只凭面积入选，临界净宽、净面积在米制和毫米制下保持一致。"""
    w, h = width / scale, height / scale
    point, frame, items = inspect(Evidence(walls=rectangle(w, h)), w, h, unit)
    assert frame.area_mm2 == pytest.approx(width * height)
    if accepted:
        assert point.area_mm2 == items[0].area_mm2 == pytest.approx(width * height)
        assert not items[0].reason
    else:
        assert "POINT_TOO_SMALL" in point.notices and not point.shape.boundary and not items


def test_irregular_wall_and_named_space():
    """局部加宽的细带总面积足够，但主要由细分支构成。房名证据阻止单凭形状误排。"""
    points = [(0, 0), (5000, 0), (5000, 200), (600, 200), (600, 650), (0, 650), (0, 0)]
    evidence = Evidence(walls=contour(points))
    point, _, items = inspect(evidence, 5000, 650, seed=(300, 300))
    assert items[0].reason == "POINT_WALL_BAND" and point.issues[0].code == "WALL_BAND"
    evidence.labels.append(("储物间", (300, 300), "name"))
    named, _, items = inspect(evidence, 5000, 650, seed=(300, 300))
    assert named.area_mm2 == items[0].area_mm2 == 1_270_000


@pytest.mark.parametrize("hint", ["name", "door", "remote", "window", "none"])
def test_small_room(hint):
    """保留有房名或边界门洞的紧凑空间。外部门、窗线和无依据构件不能扩大清单。"""
    evidence = Evidence(walls=rectangle(900, 1050))
    if hint == "name":
        evidence.labels.append(("储藏室", (400, 500), "T"))
    elif hint != "none":
        y = 1300 if hint == "remote" else 0
        evidence.symbols.append(Symbol("window" if hint == "window" else "door", Bounds(min=(100, y), max=(800, y)), "D"))
    point, frame, items = inspect(evidence, 900, 1050)
    assert point.notices == ["POINT_TOO_SMALL"] and point.area_mm2 is None
    assert frame.area_mm2 == 945000
    if hint in {"name", "door"}:
        assert len(items) == 1 and items[0].reason == "POINT_TOO_SMALL" and items[0].area_mm2 is None
        assert point.issues[0].code == "SMALL_SPACE"
    else:
        assert not items


@pytest.mark.parametrize("attached", [True, False])
def test_column_is_not_a_room(attached):
    """大柱闭合面与未接墙的室内独立柱均保留来源。相邻共边的真实房间仍能识别。"""
    column = Column("C", ((0, 0), (1200, 0), (1200, 1200), (0, 1200), (0, 0)))
    ends = [Wall(source="L", start=(-500, 0), end=(0, 0)), Wall(source="R", start=(1200, 0), end=(1700, 0))]
    evidence = Evidence(walls=ends if attached else rectangle(4000, 3000), columns=[column])
    single, framed, items = inspect(evidence, 1200 if attached else 4000, 1200 if attached else 3000)
    assert items[0].reason == "POINT_COLUMN" and not items[0].shape
    for result in [single, framed]:
        assert result.issues[0].code == "COLUMN_OVERLAP" and result.issues[0].sources == ["C"]
        assert not result.shape.boundary and not result.review_targets
    adjacent = Column("C", ((-1200, 0), (0, 0), (0, 1200), (-1200, 1200), (-1200, 0)))
    point, _, items = inspect(Evidence(walls=rectangle(4000, 3000), columns=[adjacent]), 4000, 3000)
    assert items[0].area_mm2 == point.area_mm2 == 12_000_000


@pytest.mark.parametrize("name", ["管井", "井道", "电梯井", "烟道", "电梯间", "强电间", "储物间"])
def test_shaft_label_and_manual_correction(name):
    """只匹配独立井道名称，保留原文和编号。非房间提示不禁止人工描边。"""
    evidence = Evidence(walls=rectangle(1200, 1200), labels=[(name, (600, 600), "L")])
    single, framed, items = inspect(evidence, 1200, 1200)
    if name.endswith("间"):
        assert items[0].area_mm2 == single.area_mm2 == framed.area_mm2 == 1_440_000
        return
    assert items[0].name == name and items[0].reason == "POINT_SHAFT" and not items[0].label_hints
    assert single.issues[0].label == name and single.issues[0].sources == ["L"]
    assert framed.area_mm2 is None
    shape = RoomShape(name="手工核对", boundary=[(0, 0), (1200, 0), (1200, 1200), (0, 1200)])
    assert analyze(framed.scope, evidence, shape).area_mm2 == 1_440_000


@pytest.mark.parametrize("kind", ["outline", "hidden", "outside", "open", "text", "named", "door"])
def test_visible_shaft_evidence(kind):
    """从实际预览索引筛选烟道。避免将隐藏、跨界和断开的符号误用于房间筛查。"""
    preview = drawing()
    preview.entities.clear()
    for wall in rectangle(2400, 1200):
        a, b = wall.start, wall.end
        preview.entities.append(
            SvgEntity(
                id=wall.source,
                handle=wall.source,
                layer="WALL",
                kind="LINE",
                style_id=0,
                bounds=Bounds(min=tuple(map(min, zip(a, b))), max=tuple(map(max, zip(a, b)))),
                path=f"M{a[0]},{a[1]} {b[0]},{b[1]}",
            )
        )
    right = 2600 if kind == "outside" else 1600
    path = f"M800,100 {right},100 {right},1100 800,1100" + ("" if kind == "open" else " 800,100")
    preview.entities.append(
        SvgEntity(
            id="S",
            handle="S",
            kind="LWPOLYLINE",
            layer="烟道",
            style_id=int(kind == "hidden"),
            path=path,
            bounds=Bounds(min=(800, 100), max=(right, 1100)),
        )
    )
    if kind in {"text", "named"}:
        preview.entities.append(
            SvgEntity(
                id="T",
                handle="T",
                kind="TEXT",
                layer="PUB_TEXT",
                style_id=0,
                path="",
                text="管井" if kind == "text" else "电梯间",
                bounds=Bounds(min=(500, 500), max=(500, 500)),
            )
        )
    index = RoomIndex(preview)
    scope = RoomScope(sha256=DIGEST, unit="mm", selection=Bounds(min=(-5, -5), max=(2405, 1205)))
    evidence = index.collect(scope)
    if kind == "door":
        evidence.symbols.append(Symbol("door", Bounds(min=(100, 0), max=(900, 0)), "D"))
    point, _, items = inspect(evidence, 2400, 1200)
    if kind in {"outline", "text"}:
        assert items[0].reason == "POINT_SHAFT" and point.issues[0].sources == ["T" if kind == "text" else "S"]
    else:
        assert point.area_mm2 == items[0].area_mm2 == 2_880_000
    if kind == "outline":
        # 选区中心必须仍位于内环外侧，模拟正在复核的整间房间。
        evidence.walls.extend(furniture("A", 700))
        original = analyze(scope, evidence)
        trial = exclusion_trial(original, scope, "A", evidence, lambda _: pytest.fail("Unexpected trial."))
        assert trial.status == "structure" and trial.blocking_source == "S"
