"""用可手算的环和重复定位点验证房间复核证据的边界。"""

from itertools import pairwise

import pytest
from shapely import box

from backend.domain.cad import Bounds
from backend.domain.room import BoundaryIssue, RoomPoint, RoomResult, RoomShape, Wall
from backend.domain.room_batch import BatchRequest, Probe, scan_rooms
from backend.domain.room_evidence import review_targets
from backend.domain.room_plans import PlanEvidence
from backend.domain.room_recognition import Evidence, analyze
from backend.domain.room_search import search_room
from backend.domain.room_walls import WallTolerance

REQUEST = BatchRequest(sha256="a" * 64, unit="mm")
WINDOW = Bounds(min=(0, 0), max=(6000, 4000))
TARGET = Bounds(min=(500, 500), max=(900, 900))
SCOPE = REQUEST.scope(WINDOW)


def ring(bounds: Bounds, source: str) -> list[Wall]:
    """构造一条原图多段线的四条有序墙段。"""
    corners = box(*bounds.min, *bounds.max).exterior.coords
    return [Wall(start=a, end=b, source=source) for a, b in pairwise(corners)]


def test_consistent_room_evidence():
    """点选、框选与批量使用同一原图实例，单间排除与历史快照不会污染再次扫描。"""
    evidence = Evidence(walls=ring(WINDOW, "outer") + ring(TARGET, "A/2"))
    point = RoomPoint(sha256=REQUEST.sha256, unit="mm", point=(3000, 2000))
    selected = analyze(SCOPE, evidence)
    single = search_room(point, lambda _: evidence)
    batch = scan_rooms(REQUEST, WINDOW, lambda _: evidence, None, [])
    assert selected.review_targets == single.review_targets == list(batch.review_targets.values())
    assert batch.items[0].review_sources == ["A/2"]
    target = batch.review_targets["A/2"]
    assert target.bounds == TARGET and target.size_mm == (400, 400)
    assert single.issues[0].code == "INNER_RING" and not single.scope.excluded_sources
    assert not RoomResult.model_validate(single.model_dump(exclude={"review_targets"})).review_targets

    corrected = search_room(point.model_copy(update={"excluded_sources": ["A/2"]}), lambda _: evidence)
    assert not corrected.review_targets and corrected.area_mm2 == 24_000_000
    assert len(evidence.walls) == 8 and len(corrected.excluded_walls) == 4
    assert scan_rooms(REQUEST, WINDOW, lambda _: evidence, None, []) == batch
    saved = RoomShape(boundary=corrected.shape.boundary)
    skipped = scan_rooms(REQUEST, WINDOW, lambda _: evidence, None, [saved])
    assert skipped.existing_count == 1 and not skipped.items and not skipped.review_targets


def test_multiple_seeds_reference_one_instance(monkeypatch):
    """两个定位点共享同一组实例，保留各自的点，同名块子图元不可跨实例合并。"""
    other = Bounds(min=(5000, 500), max=(5400, 900))
    value = Evidence(walls=ring(WINDOW, "outer") + ring(TARGET, "A/2") + ring(other, "B/2"))
    probes = [Probe((2800, 2000), box(0, 0, 6000, 4000)), Probe((3200, 2000), box(1, 1, 5999, 3999))]
    monkeypatch.setattr("backend.domain.room_batch.discover", lambda *_: iter(probes))
    plans = PlanEvidence(walls=[(w.start, w.end) for w in value.walls])
    batch = scan_rooms(REQUEST, WINDOW, lambda _: value, None, [], plan_evidence=lambda: plans)
    assert batch.review_groups == [[0, 1]]
    assert [item.seed for item in batch.items] == [probe.seed for probe in probes]
    assert set(batch.review_targets) == {"A/2", "B/2"}
    assert all(set(item.review_sources) == {"A/2", "B/2"} for item in batch.items)
    saved = RoomShape(boundary=[(0, 0), (3000, 0), (3000, 4000), (0, 4000)])
    partial = scan_rooms(REQUEST, WINDOW, lambda _: value, None, [saved], plan_evidence=lambda: plans)
    assert partial.existing_count == 1 and [item.seed for item in partial.items] == [probes[1].seed]
    assert not partial.review_groups


@pytest.mark.parametrize("reason", ["open", "branch", "column", "multiple", "partition", "partial", "unknown_unit"])
def test_ambiguous_geometry_is_not_an_independent_ring(reason):
    """不完整、多源、有分支或结构来源只保留原始疑点，避免建议整实例排除。"""
    walls = ring(TARGET, "A")
    issue = BoundaryIssue(code="INNER_RING", bounds=TARGET, sources=["A"])
    if reason == "open":
        walls.pop()
    elif reason == "branch":
        walls.append(Wall(start=walls[-1].end, end=(1000, 1500), source="A"))
    elif reason == "multiple":
        issue.sources.append("B")
    elif reason == "partition":
        issue.code = "PARTITION"
    elif reason == "partial":
        issue.bounds = WINDOW
    scale = None if reason == "unknown_unit" else 1.0
    columns = {"A"} if reason == "column" else set()
    assert not review_targets([issue], walls, columns, scale, WallTolerance.for_scope(SCOPE, scale))


def test_units_and_duplicate_issues():
    """按实际单位换算尺寸，同一实例重复报告只生成一个复核目标。"""
    issue = BoundaryIssue(code="INNER_RING", bounds=TARGET, sources=["A"])
    targets = review_targets([issue, issue], ring(TARGET, "A"), set(), 10, WallTolerance.for_scope(SCOPE, 10))
    assert len(targets) == 1 and targets[0].size_mm == (4000, 4000)
