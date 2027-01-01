"""用可手算的墙段核验批量候选、空间隔离和资源上限。"""

from itertools import pairwise

import pytest
from pydantic import ValidationError

from backend.domain.cad import Bounds
from backend.domain.room import RoomShape, Wall
from backend.domain.room_batch import BatchRequest, scan_rooms
from backend.domain.room_recognition import Evidence, RoomError

DRAWING = Bounds(min=(0, 0), max=(10000, 4000))
REQUEST = BatchRequest(sha256="a" * 64, unit="mm")


def rectangle(left: int, right: int) -> RoomShape:
    """生成与左邻居共墙的矩形房间。"""
    return RoomShape(boundary=[(left, 0), (right, 0), (right, 4000), (left, 4000)])


def evidence(*shapes: RoomShape) -> Evidence:
    """保留重复共墙，验证切分构面不会重复计算面积。"""
    walls = []
    for shape in shapes:
        for start, end in pairwise(shape.boundary + shape.boundary[:1]):
            walls.append(Wall(start=start, end=end, source=str(len(walls))))
    return Evidence(walls=walls)


def test_unlabelled_and_overlap():
    """无名房间按轮廓枚举，共墙不冲突，部分重叠只进入待复核。"""
    left, right = rectangle(0, 5000), rectangle(5000, 10000)
    value = evidence(left, right)
    batch = scan_rooms(REQUEST, DRAWING, lambda _: value, None, [left])
    assert batch.existing_count == 1 and len(batch.items) == 1
    item = batch.items[0]
    assert item.reason is None and item.seed[0] > 5000 and item.area_mm2 == 20_000_000
    partial = scan_rooms(REQUEST, DRAWING, lambda _: value, None, [rectangle(1000, 6000)])
    assert [item.reason for item in partial.items] == ["ROOM_OVERLAP", "ROOM_OVERLAP"]
    clipped = REQUEST.model_copy(update={"selection": Bounds(min=(0, 0), max=(4100, 4000))})
    assert not scan_rooms(clipped, DRAWING, lambda _: value, None, []).items


def test_density_and_limits(monkeypatch):
    """交叠分区会重复发现同一房间，去重后只保留一次点选结果。"""
    value = evidence(rectangle(3000, 7000))

    def partition(scope):
        """模拟全图过密，分区和局部证据均可用。"""
        if scope.selection == DRAWING:
            raise RoomError("ROOM_TOO_DENSE")
        return value

    batch = scan_rooms(REQUEST, DRAWING, partition, None, [])
    assert len(batch.items) == 1 and not batch.truncated and batch.items[0].area_mm2 == 16_000_000
    monkeypatch.setattr("backend.domain.room_batch.MAX_DEPTH", 0)
    batch = scan_rooms(REQUEST, DRAWING, partition, None, [])
    assert batch.truncated and batch.items[0].reason == "ROOM_TOO_DENSE"
    monkeypatch.setattr("backend.domain.room_batch.MAX_PROBES", 1)
    pair = evidence(rectangle(0, 5000), rectangle(5000, 10000))
    limited = scan_rooms(REQUEST, DRAWING, lambda _: pair, None, [])
    assert limited.truncated and len(limited.items) == 1


def test_invalid_and_calibrated():
    """批量扫描禁止全局排除项、退化框和未标定比例。"""
    for extra in [{"excluded_sources": ["A"]}, {"selection": {"min": [0, 0], "max": [0, 1]}}]:
        with pytest.raises(ValidationError):
            BatchRequest.model_validate(REQUEST.model_dump() | extra)
    with pytest.raises(RoomError, match="ROOM_UNIT"):
        scan_rooms(BatchRequest(sha256=REQUEST.sha256), DRAWING, lambda _: Evidence(), None, [])
    calibrated = BatchRequest(sha256=REQUEST.sha256, unit="custom", calibration={"entity_id": "A", "length_mm": 500})
    value = evidence(rectangle(0, 5000))
    value.reference_length = 1000
    batch = scan_rooms(calibrated, DRAWING, lambda _: value, 1000, [], 0.5)
    assert batch.items[0].area_mm2 == 5_000_000
    assert not scan_rooms(REQUEST, DRAWING, lambda _: Evidence(), None, []).items


def test_conflict_with_saved_correction():
    """未排除的误分层内环仍提示冲突，已人工确认的房间不用重复校正。"""
    outer = rectangle(0, 5000)
    inner = RoomShape(boundary=[(500, 500), (900, 500), (900, 900), (500, 900)])
    value = evidence(outer, inner)
    value.labels = [("包厢", (2000, 2000), "L"), ("包厢", (2000, 2000), "L2")]
    batch = scan_rooms(REQUEST, DRAWING, lambda _: value, None, [])
    assert len(batch.items) == 1 and batch.items[0].reason == "POINT_CONFLICT"
    restored = scan_rooms(REQUEST, DRAWING, lambda _: value, None, [outer])
    assert restored.existing_count == 1 and not restored.items
    assert len(value.walls) == 8
