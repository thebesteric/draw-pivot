"""相邻疑点只折叠展示，跨平面、共墙和来源不足时保持独立。"""

from itertools import pairwise

import pytest
from shapely import box

from backend.domain.cad import Bounds
from backend.domain.room import BoundaryIssue, Wall
from backend.domain.room_batch import BatchRequest, Probe, scan_rooms
from backend.domain.room_plans import PlanEvidence, PlanRegion, PlanResult
from backend.domain.room_recognition import Evidence, analyze
from backend.domain.room_review_groups import ReviewGroups

REQUEST = BatchRequest(sha256="a" * 64, unit="mm")
WINDOW = Bounds(min=(0, 0), max=(6000, 4000))
PLANS = PlanResult(regions=[PlanRegion(key="a", bounds=WINDOW)])
RING = BoundaryIssue(code="INNER_RING", bounds=Bounds(min=(2700, 1200), max=(2900, 1400)), sources=["A/2"])
LABEL = BoundaryIssue(code="LABELS", bounds=Bounds(min=(2200, 2200), max=(2200, 2200)), sources=["L"], label="卫生间")


def conflicts(issues: list[BoundaryIssue], reason: str = "POINT_CONFLICT") -> ReviewGroups:
    """构造两个不同定位点，确保只改变指定证据时能区分各类误并。"""
    groups = ReviewGroups(1)
    single = analyze(REQUEST.scope(WINDOW), Evidence())
    single.issues = [RING, LABEL]
    groups.add(1, (2900, 2000), WINDOW, "POINT_CONFLICT", "", single)
    single.issues = issues
    groups.add(5, (3100, 2000), WINDOW, reason, "", single)
    return groups


def test_plane_isolation():
    """同名平面、越界、归属歧义或分区不完整，即使证据完全相同也不归并。"""
    groups = conflicts([LABEL, RING])
    assert groups.resolve(PLANS) == [[1, 5]]
    left = PlanRegion(key="left", bounds=Bounds(min=(0, 0), max=(3000, 4000)), title="一层")
    right = PlanRegion(key="right", bounds=Bounds(min=(3000, 0), max=(6000, 4000)), title="一层")
    for regions in ([], [left], [left, right], [left, *PLANS.regions]):
        assert not groups.resolve(PlanResult(regions=regions))
    assert not groups.resolve(PlanResult(regions=PLANS.regions, limited=True))


@pytest.mark.parametrize("change", ["instance", "position", "text", "missing", "reason", "partial"])
def test_same_location_is_insufficient(change):
    """共用局部句柄、定位框或部分证据不足以认定同一疑点。"""
    ring, label = RING.model_copy(), LABEL.model_copy()
    if change == "instance":
        ring.sources = ["B/2"]
    elif change == "position":
        ring.bounds = Bounds(min=(3100, 1200), max=(3300, 1400))
    elif change == "text":
        label.label = "主卧"
    elif change == "missing":
        ring.sources = []
    reason = "POINT_SHAFT" if change == "reason" else "POINT_CONFLICT"
    assert not conflicts([ring] if change == "partial" else [ring, label], reason).resolve(PLANS)


def test_opposite_sides_of_gap():
    """定位框完全重合且仅相距 100 mm，若隔着断口仍需各自核对。"""
    groups = ReviewGroups(1)
    single = analyze(REQUEST.scope(WINDOW), Evidence())
    single.issues = [BoundaryIssue(code="GAP", bounds=Bounds(min=(3000, 1000), max=(3000, 3000)), sources=["w"])]
    for i, x in enumerate([2950, 3050, 3100]):
        groups.add(i, (x, 2000), WINDOW, "POINT_SEARCH_LIMIT", "", single)
    assert groups.resolve(PLANS) == [[1, 2]]


@pytest.mark.parametrize("unit, scale", [("mm", 1), ("m", 1000)])
@pytest.mark.parametrize("case", ["chain", "distance", "wall", "name", "overlap", "no_plan"])
def test_shared_opening(monkeypatch, unit, scale, case):
    """同一缺口按实际毫米距离与定位范围成组，阻止链式合并、隔墙和异名误并。"""
    drawing = Bounds(min=(0, 0), max=(6000 / scale, 4000 / scale))
    vertices = [(0, 0), (0, 4000), (6000, 4000), (6000, 0)]
    edges = list(pairwise(vertices))
    if case == "wall":
        edges.append(((2900, 0), (2900, 3000)))
    walls = [Wall(start=(x / scale, y / scale), end=(u / scale, v / scale), source=str(i)) for i, ((x, y), (u, v)) in enumerate(edges)]
    plans = PlanEvidence(walls=[(w.start, w.end) for w in walls])
    probes = []
    positions = [2750, 3001 if case == "distance" else 3000]
    if case == "chain":
        positions.append(3250)
    for i, x in enumerate(positions):
        radius = 600 if i and case == "overlap" else 1500
        bounds = box((x - radius) / scale, 500 / scale, (x + radius) / scale, 3500 / scale)
        probes.append(Probe((x / scale, 2000 / scale), bounds, "主卧" if i and case == "name" else ""))
    monkeypatch.setattr("backend.domain.room_batch.discover", lambda *_: iter(probes))
    request = BatchRequest(sha256=REQUEST.sha256, unit=unit)
    batch = scan_rooms(request, drawing, lambda _: Evidence(walls=walls), None, [], plan_evidence=None if case == "no_plan" else lambda: plans)
    assert [item.reason for item in batch.items] == ["POINT_SEARCH_LIMIT"] * len(probes)
    assert batch.review_groups == ([[0, 1]] if case == "chain" else [])
