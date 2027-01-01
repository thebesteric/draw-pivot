"""验证从室内点逐级检索、拒绝不可信轮廓及证据可追溯性。"""

from itertools import pairwise

import pytest
from pydantic import ValidationError

from backend.adapters.cad.room import RoomIndex
from backend.domain.cad import Bounds
from backend.domain.room import Calibration, RoomPoint, Wall
from backend.domain.room_recognition import Evidence, RoomError, Symbol
from backend.domain.room_search import RADII_MM, search_room
from backend.tests.test_room_geometry import drawing

DIGEST = "a" * 64


def contour(points):
    """按原始方向生成带有实例路径的墙线，是否闭合由样图指定。"""
    return [Wall(start=a, end=b, source=f"W/{i}") for i, (a, b) in enumerate(pairwise(points))]


def rectangle(width, height):
    """构造西南角在原点的封闭矩形。"""
    return contour([(0, 0), (width, 0), (width, height), (0, height), (0, 0)])


def pick(evidence, point, unit="mm", **kwargs):
    """以同一份只读证据验证各级选区不会被当作真实墙线。"""
    request = RoomPoint(sha256=DIGEST, point=point, unit=unit, **kwargs)
    return search_room(request, lambda _: evidence, evidence.reference_length)


def test_room_index_keeps_off_center_point_and_sources():
    """靠近西南角点击，家具和冻结墙不参与分隔，选区外标定仍可使用。"""
    data = drawing()
    data.entities.extend(
        [
            data.entities[1].model_copy(update={"id": "N", "bounds": Bounds(min=(0, 4000), max=(5000, 4000)), "path": "M0,4000 5000,4000"}),
            data.entities[1].model_copy(update={"id": "E", "bounds": Bounds(min=(5000, 0), max=(5000, 4000)), "path": "M5000,0 5000,4000"}),
        ]
    )
    before = data.model_dump_json()
    index = RoomIndex(data)
    calls = []

    def collect(scope):
        """记录检索范围，确保只在尚未找到完整边界时扩展。"""
        calls.append(scope.selection.max[0] - 100)
        return index.collect(scope)

    request = RoomPoint(sha256=DIGEST, point=(100, 300), unit="custom", calibration=Calibration(entity_id="L", length_mm=500))
    result = search_room(request, collect, index.reference_length("L"))
    assert calls == [1500, 3000, 6000]
    assert result.rules_version == "room-4" and result.scope.seed == request.point
    assert result.area_mm2 == pytest.approx(20_000_000)
    assert result.shape.name == "小包厢" and result.name_source == "T"
    assert result.opening_sources == [["D"]]
    assert {key for edge in result.edge_sources for key in edge} == {"A/2", "B/1", "E", "N"}
    assert search_room(request, index.collect, index.reference_length("L")) == result
    assert data.model_dump_json() == before


def test_l_shape_and_shared_wall():
    """L 形凹角的另一侧是独立房间，点击公共边和墙角时不猜测归属。"""
    walls = rectangle(6, 5) + contour([(2, 5), (2, 2), (6, 2)])
    evidence = Evidence(walls=walls, labels=[("客厅", (1, 4), "L"), ("卧室", (4, 3), "B")])
    living = pick(evidence, (5.5, 1), "m")
    assert living.shape.name == "客厅" and living.area_mm2 == pytest.approx(18_000_000)
    assert len(living.shape.boundary) == 6
    assert pick(evidence, (3, 3), "m").area_mm2 == pytest.approx(12_000_000)
    for p in [(2, 3), (2, 2), (2.0005, 2.5)]:
        assert pick(evidence, p, "m").notices == ["POINT_ON_WALL"]


def test_opening_or_search_limit():
    """开口只有得到同跨度门洞支持时才能闭合，搜索范围本身不得成为第四面墙。"""
    walls = contour([(1000, 0), (0, 0), (0, 4000), (5000, 4000), (5000, 0), (1900, 0)])
    evidence = Evidence(walls=walls)
    failed = pick(evidence, (1000, 2000))
    assert failed.notices == ["POINT_SEARCH_LIMIT"] and failed.area_mm2 is None
    assert failed.scope.selection.max[0] == 1000 + RADII_MM[-1]
    evidence.symbols.append(Symbol("door", Bounds(min=(1000, 0), max=(1900, 900)), "D/1"))
    assert pick(evidence, (1000, 2000)).opening_sources == [["D/1"]]
    assert pick(evidence, (1450, 0)).notices == ["POINT_ON_WALL"]


def test_window_and_repeated_room_names():
    """窗口与原图路径关联，重叠文字可以复用，异地同名时拒绝合并两间。"""
    label = ("包厢", (800, 2000), "A")
    window = Symbol("window", Bounds(min=(800, 3950), max=(2400, 4050)), "WIN/1")
    evidence = Evidence(walls=rectangle(6000, 4000), symbols=[window], labels=[label, label])
    result = pick(evidence, (1500, 1800))
    assert result.area_mm2 == pytest.approx(24_000_000)
    assert result.opening_sources == [["WIN/1"]] and result.shape.openings[0].kind == "window"
    assert set(result.shape.boundary) == {(0, 0), (0, 4000), (6000, 4000), (6000, 0)}
    evidence.labels[1] = ("包厢", (4800, 2000), "B")
    assert pick(evidence, (1500, 1800)).notices == ["POINT_CONFLICT"]


@pytest.mark.parametrize(
    ("evidence", "point", "notice"),
    [
        (Evidence(), (0, 0), "POINT_NO_WALLS"),
        (Evidence(walls=rectangle(200, 10000)), (90, 5000), "POINT_TOO_SMALL"),
        (Evidence(walls=rectangle(800, 800)), (400, 400), "POINT_TOO_SMALL"),
        (Evidence(walls=rectangle(20000, 18000)), (9000, 9000), "POINT_TOO_LARGE"),
        (Evidence(walls=rectangle(6000, 4000) + contour([(3000, 0), (3000, 3800)])), (1500, 2000), "POINT_CONFLICT"),
        (Evidence(walls=rectangle(6000, 4000), labels=[("卧室", (100, 200), "A"), ("客厅", (3000, 300), "B")]), (800, 900), "POINT_CONFLICT"),
        (Evidence(walls=rectangle(6000, 4000) + contour([(1000, 1000), (2000, 1000), (2000, 2000), (1000, 1000)])), (3000, 2000), "POINT_CONFLICT"),
    ],
)
def test_reject_ambiguous_faces(evidence, point, notice):
    """没有墙、墙带、小构件、整层外框、悬空墙、房名冲突或内环都不返回猜测面积。"""
    result = pick(evidence, point)
    assert result.notices == [notice] and result.area_mm2 is None and not result.shape.boundary


def test_point_validation():
    """拒绝非有限点击、未知比例和缺失的标定直线。"""
    with pytest.raises(ValidationError):
        pick(Evidence(), (float("nan"), 0))
    with pytest.raises(RoomError, match="ROOM_UNIT"):
        pick(Evidence(), (0, 0), None)
    with pytest.raises(RoomError, match="ROOM_CALIBRATION"):
        pick(Evidence(), (0, 0), "custom", calibration=Calibration(entity_id="missing", length_mm=500))
