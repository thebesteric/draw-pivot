"""验证平面留白、重名与证据不足时的保守处理。"""

import pytest
from pydantic import ValidationError

from backend.domain.cad import Bounds
from backend.domain.room_plans import PlanEvidence, PlanRequest, PlanTitle, detect_plans
from backend.domain.room_recognition import RoomError

SHEET = Bounds(min=(-5, -20), max=(32, 12))
REQUEST = PlanRequest(sha256="a" * 64, unit="m")


def walls(x: float, y: float):
    """构造四边外框，坐标单位米。"""
    return [((x, y), (x + 5, y)), ((x, y), (x, y + 4)), ((x + 5, y), (x + 5, y + 4)), ((x, y + 4), (x + 5, y + 4))]


def test_same_name_and_sparse():
    """分隔上下左右排布的同名平面与无名开口平面，顺序不依赖原件导出顺序。"""
    data = PlanEvidence(
        walls=walls(0, 0) + walls(0, -11) + walls(14, 0)[:3],
        titles=[PlanTitle(text="9层平面图", source="A", position=(3, 6)), PlanTitle(text="９ 层平面图", source="B", position=(3, -6))],
        labels=[("客厅", (2, 2)), ("客厅", (2, 2)), ("客厅", (2, -9))],
    )
    plans = detect_plans(REQUEST, SHEET, data)
    first, other, last = plans.regions
    assert not plans.limited and len({r.key for r in plans.regions}) == 3
    assert first.title_issue == last.title_issue == "DUPLICATE"
    assert first.title == "9层平面图" and last.title == "９ 层平面图" and last.sources[0].source == "B"
    assert other.title is None and other.title_issue == "MISSING"
    assert first.label_count == last.label_count == 1 and not other.label_count
    assert first.bounds == Bounds(min=(-1.5, -1.5), max=(6.5, 5.5))
    assert not first.bounds.intersects(other.bounds) and not first.bounds.intersects(last.bounds)
    data.walls.reverse()
    assert plans == detect_plans(REQUEST, SHEET, data)


def test_ambiguous():
    """位于两图中间或一图对应多个不同图名时均不自动指定。"""
    title = PlanTitle(text="一层平面图", position=(9, 3), source="A")
    data = PlanEvidence(walls=walls(0, 0) + walls(13, 0), titles=[title])
    for item in detect_plans(REQUEST, SHEET, data).regions:
        assert item.title_issue == "AMBIGUOUS" and item.title is None and item.sources == [title]
    data.titles = [PlanTitle(text=f"{i}层平面图", position=(i, 5), source=str(i)) for i in (1, 2)]
    a, b = detect_plans(REQUEST, SHEET, data).regions
    assert a.title_issue == "AMBIGUOUS" and a.title is None and len(a.sources) == 2
    assert b.title_issue == "MISSING" and not b.sources


def test_calibration_and_edges():
    """换算后按真实宽度分隔，贯穿空带的墙线与狭窄门洞不可触发分区。"""
    custom = PlanRequest(sha256=REQUEST.sha256, unit="custom", calibration={"entity_id": "X", "length_mm": 5000})
    data = PlanEvidence(walls=walls(0, 0) + walls(10, 0))
    assert detect_plans(custom, SHEET, data, 5) == detect_plans(REQUEST, SHEET, data)
    assert len(detect_plans(custom, SHEET, data, 10).regions) == 1
    data.walls.append(((0, 2), (14, 2)))
    assert len(detect_plans(REQUEST, SHEET, data).regions) == 1
    assert not detect_plans(REQUEST, SHEET, PlanEvidence(labels=[("书房", (3, 3))])).regions
    with pytest.raises(RoomError, match="ROOM_CALIBRATION"):
        detect_plans(custom, SHEET, data, None)
    with pytest.raises(ValidationError):
        PlanRequest(sha256=REQUEST.sha256, unit="m", excluded_sources=["A"])


def test_limit(monkeypatch):
    """超过分区上限时保留剩余范围并提醒用户，不截掉末尾平面。"""
    monkeypatch.setattr("backend.domain.room_plans.MAX_PLANS", 2)
    plans = detect_plans(REQUEST, SHEET, PlanEvidence(walls=walls(0, 0) + walls(12, 0) + walls(22, 0)))
    assert plans.limited and len(plans.regions) == 2
    assert plans.regions[0].bounds.min[0] == -1.5 and plans.regions[-1].bounds.max[0] == 28.5
