"""验证标准 DWG 的测量结果，同时用人为偏差验证验收工具确实能够拒绝回归。"""

from dataclasses import replace

import pytest

from backend.adapters.cad.reader import converter
from backend.core.config import Settings
from backend.domain.cad import Bounds
from backend.domain.room import Opening, RoomResult, RoomScope, RoomShape
from backend.services.errors import StorageUnavailable
from backend.tests.fixtures.room_references import DINING, ROOMS
from scripts.verify_room_accuracy import Measurement, boundary_error, measure, verify


def test_standard_room_drawings():
    """使用真实转换器完成所有正反例，未部署时仍单独执行离线指标测试。"""
    settings = Settings()
    try:
        converter(settings)
    except StorageUnavailable:
        pytest.skip("未安装 LibreDWG")
    rows, rejections = verify(settings)
    assert len(rows) == 18
    assert {(r.key, r.mode) for r in rows} == {(case.key, mode) for case in ROOMS for mode in ("point-1", "point-2", "frame")}
    assert set(rejections) == {"wall", "strip", "threshold", "gap", "gap-frame", "ring", "ring-frame", "missing-scale"}
    assert not [row for row in rows if not row.passed]
    assert all((row.width_mm is None) == (row.key == "study") for row in rows)


def test_boundary_correspondence():
    """首点、绕行方向和严格共线的冗余顶点不改变误差，整体平移及凹角变化必须能检出。"""
    assert boundary_error(DINING, [DINING[1], (500, 150), DINING[0], DINING[3], DINING[2]]) == 0
    assert boundary_error(DINING, [(x + 3, y - 4) for x, y in DINING]) == 5
    corners = list(ROOMS[4].corners)
    corners[3] = (corners[3][0] - 0.004, corners[3][1])
    assert boundary_error(ROOMS[4].corners, corners) == pytest.approx(0.004)
    with pytest.raises(ValueError, match="corner count"):
        boundary_error(DINING, list(DINING[:3]))


def dining_result() -> RoomResult:
    """构造与设计值一致的反向边，单独扰动门洞位置、宽度、面积和来源。"""
    return RoomResult(
        scope=RoomScope(sha256="a" * 64, unit="mm", selection=Bounds(min=(0, 0), max=(6000, 4200))),
        shape=RoomShape(name="餐厅 01", boundary=list(reversed(DINING)), openings=[Opening(kind="door", edge=2, start=3750 / 5700, end=4650 / 5700)]),
        area_mm2=22_230_000,
        walls=[],
        edge_sources=[],
        opening_sources=[["37"]],
        name_source="4C",
        to_mm=(1, 0, 0),
        to_source=(1, 0, 0),
        notices=[],
    )


def test_moved_door_and_area():
    """门洞整体平移不改变宽度和面积，端点误差应能独立使该结果失败。"""
    result = dining_result()
    assert measure(ROOMS[0], "frame", result).passed
    door = result.shape.openings[0]
    door.start += 2 / 5700
    door.end += 2 / 5700
    moved = measure(ROOMS[0], "frame", result)
    assert not moved.passed and moved.width_mm == pytest.approx(0, abs=1e-9)
    assert moved.endpoint_mm == pytest.approx(2) and moved.area_percent == 0
    door.end += 3 / 5700
    assert measure(ROOMS[0], "frame", result).width_mm == pytest.approx(3)
    result = dining_result()
    result.area_mm2 *= 1.002
    wrong = measure(ROOMS[0], "frame", result)
    assert not wrong.passed and wrong.area_percent == pytest.approx(0.2)


@pytest.mark.parametrize("fault", ["kind", "missing", "source", "scale", "label"])
def test_incomplete_measurements_fail(fault):
    """错误类型、漏洞、缺少来源、比例异常和房名错配均不能被当成零误差。"""
    result = dining_result()
    if fault == "kind":
        result.shape.openings[0].kind = "window"
    elif fault == "missing":
        result.shape.openings.clear()
    elif fault == "source":
        result.opening_sources = [[]]
    elif fault == "scale":
        result.to_mm = (2, 0, 0)
    else:
        result.shape.name = "其他房间"
    with pytest.raises(ValueError):
        measure(ROOMS[0], "frame", result)


def test_thresholds_before_rounding():
    """阈值本身允许通过，超限不能被输出格式的四舍五入掩盖。"""
    row = Measurement("limit", "frame", 1, 0.1, 1, 1)
    assert row.passed
    for field in ("boundary_mm", "area_percent", "width_mm", "endpoint_mm"):
        assert not replace(row, **{field: getattr(row, field) + 1e-11}).passed
