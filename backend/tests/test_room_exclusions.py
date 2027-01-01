"""图元排除只改变一份分析输入，不能污染其他房间、旧记录或重新校正的证据。"""

from dataclasses import replace
from itertools import pairwise

import pytest
from pydantic import ValidationError

from backend.domain.cad import Bounds
from backend.domain.room import RoomPoint, RoomResult, RoomScope, Wall
from backend.domain.room_recognition import Evidence, RoomError, analyze
from backend.domain.room_search import search_room
from backend.tests.test_room_search import DIGEST, rectangle


def furniture(source: str, x: int) -> list[Wall]:
    """同一块的多个实例分别展开成四段，实例路径不能按末级句柄匹配。"""
    points = [(x, 500), (x + 400, 500), (x + 400, 900), (x, 900), (x, 500)]
    return [Wall(start=a, end=b, source=source) for a, b in pairwise(points)]


def test_multi_exclusion_and_restoration():
    """确认校正时重建排除墙段，逐个恢复时剩余的冲突重新出现。"""
    ev = Evidence(walls=rectangle(6000, 4000) + furniture("A/7", 1200) + furniture("B/7", 4000))
    scope = RoomScope(sha256=DIGEST, unit="mm", selection=Bounds(min=(-5, -5), max=(6100, 4100)))
    before = analyze(scope, ev)
    assert {i.sources[0] for i in before.issues} == {"A/7", "B/7"}
    single = scope.model_copy(update={"excluded_sources": ["B/7"]})
    partial = analyze(single, ev)
    assert partial.area_mm2 is None and partial.issues[0].sources == ["A/7"]
    both = scope.model_copy(update={"excluded_sources": ["A/7", "B/7"]})
    candidate = analyze(both, ev)
    assert candidate.area_mm2 == 24_000_000 and len(candidate.excluded_walls) == 8 and len(candidate.walls) == 4
    assert candidate.rules_version == "room-5"
    candidate.shape.name = "手工房名"
    confirmed = analyze(both, ev, candidate.shape)
    assert confirmed.excluded_walls == candidate.excluded_walls
    assert not any(key in both.excluded_sources for refs in confirmed.edge_sources for key in refs)
    assert analyze(single, ev) == partial and analyze(scope, ev) == before and len(ev.walls) == 12
    # 历史快照无需批量改写即可恢复。
    old = before.model_dump()
    del old["scope"]["excluded_sources"], old["excluded_walls"]
    assert RoomResult.model_validate(old) == before


def test_point_exclusion_waits_for_larger_scope():
    """远处误分层实体在扩圈后才出现，复查最初点击点时应沿用清单。"""
    outer = rectangle(6000, 4000)
    ev = Evidence(walls=outer + furniture("B/7", 4700))
    seen = []

    def collect(scope):
        """模拟索引仅在搜索框命中后提供右侧墙与内环。"""
        seen.append(scope.selection.max[0])
        return ev if scope.selection.max[0] > 6000 else replace(ev, walls=outer[:1])

    request = RoomPoint(sha256=DIGEST, unit="mm", point=(1000, 1700), excluded_sources=["B/7"])
    result = search_room(request, collect)
    assert seen == [2500, 4000, 7000] and result.area_mm2 == 24_000_000
    assert result.scope.excluded_sources == ["B/7"] and len(result.excluded_walls) == 4
    with pytest.raises(RoomError, match="ROOM_EXCLUSION"):
        search_room(request.model_copy(update={"excluded_sources": ["7"]}), collect)


@pytest.mark.parametrize("ids", [[""], ["a b"], ["x" * 257], ["A", "A"], [str(i) for i in range(33)]])
def test_invalid_paths(ids):
    """拒绝无效标识、重复选择与超出清单限制的请求。"""
    with pytest.raises(ValidationError):
        RoomPoint(sha256=DIGEST, unit="mm", point=(0, 0), excluded_sources=ids)


def test_invalid_scope_and_manual_confirm():
    """范围外墙线、仅包围盒相交的斜线和非墙图元均不可排除，保存校正稿也要检查。"""
    walls = rectangle(5000, 4000)
    walls.extend([Wall(start=(-5, -5), end=(-6, -6), source="far"), Wall(start=(-400, 30), end=(30, -400), source="slope")])
    ev = Evidence(walls=walls, labels=[("书房", (1000, 2000), "title")])
    scope = RoomScope(sha256=DIGEST, unit="mm", selection=Bounds(min=(0, 0), max=(5000, 4000)))
    shape = analyze(scope, ev).shape
    for key in ("far", "slope", "title", "unknown"):
        invalid = scope.model_copy(update={"excluded_sources": ["W/0", key]})
        for manual in (None, shape):
            with pytest.raises(RoomError, match="ROOM_EXCLUSION"):
                analyze(invalid, ev, manual)
