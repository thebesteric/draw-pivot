"""用固定描边验证实图复核口径，不读取外部项目原件。"""

from dataclasses import replace
from hashlib import sha256
from math import dist

import pytest
from shapely import Polygon

from backend.domain.cad import Bounds
from backend.domain.room import RoomScope, Wall
from backend.domain.room_recognition import Evidence, filter_walls
from backend.tests.fixtures.room_references import ReferenceOpening
from scripts.compare_room_reference import LARGE, SMALL, check_digest, coffee_table_review, trace


@pytest.mark.parametrize(("room", "area", "widths"), [(LARGE, 46_216_000, [1600]), (SMALL, 33_534_925.28, [1400, 3000])])
def test_reference_dimensions(room, area, widths):
    """两份量图稿都应形成单环，按边方向还原的门窗宽度与原图量取值一致。"""
    shape = trace(room)
    polygon = Polygon(shape.boundary)
    assert polygon.is_valid and len(shape.boundary) == 14
    assert polygon.area == pytest.approx(area, abs=0.001)
    for o, width, expected in zip(shape.openings, widths, room.openings, strict=True):
        a, b = shape.boundary[o.edge], shape.boundary[(o.edge + 1) % len(shape.boundary)]
        assert o.kind == expected.kind
        assert (o.end - o.start) * dist(a, b) == pytest.approx(width)
        assert sorted(a[0] + t * (b[0] - a[0]) for t in (o.start, o.end)) == pytest.approx([expected.a[0], expected.b[0]])
    assert Polygon(LARGE.corners).distance(Polygon(SMALL.corners)) == pytest.approx(160)


def test_reject_cross_corner():
    """跨角的门不能被压缩为墙边内的一部分。"""
    invalid = ReferenceOpening("door", (377000, 21838.175), (380000, 21838.175))
    with pytest.raises(ValueError, match="surveyed edge"):
        trace(replace(SMALL, openings=(invalid,)))


def test_ring_control_is_local():
    """只从对照副本移除目标实体，不按句柄后缀删除其他实例或清空原始墙线。"""
    walls = [Wall(start=(0, 0), end=(0, 1), source=key) for key in ("4E46", "block/4E46", "4E45")]
    evidence = Evidence(walls=walls)
    scope = RoomScope(sha256="a" * 64, selection=Bounds(min=(-1, -1), max=(2, 2)), excluded_sources=["4E46"])
    comparison, removed = filter_walls(scope, evidence)
    assert removed == [walls[0]]
    assert [w.source for w in comparison.walls] == ["block/4E46", "4E45"]
    assert [w.source for w in evidence.walls] == ["4E46", "block/4E46", "4E45"]


def test_coffee_table_keeps_room_area():
    """用户确认的茶几不扣减净面积，误扣数据仅作对照。"""
    review = coffee_table_review(Polygon(trace(SMALL).boundary).area, 765_568.47)
    assert review["classification"] == "coffee_table" and review["deduction_mm2"] == 0
    assert review["reviewed_room_area_mm2"] == pytest.approx(33_534_925.28, abs=0.001)
    assert review["if_deducted_mm2"] == pytest.approx(32_769_356.81, abs=0.001)


def test_reference_file_changed(tmp_path):
    """同名不同版的文件不能复用当前描边数据。"""
    path = tmp_path / "plan.dwg"
    path.write_bytes(b"sample")
    digest = sha256(b"sample").hexdigest()
    check_digest(path, digest)
    path.write_bytes(b"new revision")
    with pytest.raises(ValueError, match="calibrated reference"):
        check_digest(path, digest)
