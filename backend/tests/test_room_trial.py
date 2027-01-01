"""验证单实例试算的结构保护、原始证据隔离和门窗对照。"""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from backend.domain.cad import Bounds
from backend.domain.room import MAX_EXCLUSIONS, RoomPoint, RoomScope, Wall
from backend.domain.room_columns import Column
from backend.domain.room_openings import Symbol
from backend.domain.room_recognition import Evidence, analyze
from backend.domain.room_search import search_room
from backend.domain.room_trial import exclusion_trial
from backend.tests.test_room_exclusions import furniture
from backend.tests.test_room_search import DIGEST, rectangle

SCOPE = RoomScope(sha256=DIGEST, unit="mm", selection=Bounds(min=(-5, -5), max=(6100, 4100)))
POINT = RoomPoint(sha256=DIGEST, unit="mm", point=(3100, 1700))


def example():
    """一个内环和两个可定位的洞口，外框没有断口。"""
    return Evidence(
        walls=rectangle(6000, 4000) + furniture("A/7", 1200),
        symbols=[
            Symbol("door", Bounds(min=(2300, 0), max=(3200, 0)), "D"),
            Symbol("window", Bounds(min=(6000, 1600), max=(6000, 3000)), "W"),
        ],
    )


@pytest.mark.parametrize("scope", [POINT, SCOPE])
def test_existing_exclusions(scope):
    """保留旧清单，只排除指定实例，点选仍用原始点，框选仍用原范围。"""
    evidence = example()
    evidence.walls.extend(furniture("B/7", 4200))
    request = scope.model_copy(update={"excluded_sources": ["B/7"]})

    def recognize(value):
        """按原始输入类型复用相同识别器。"""
        assert type(value) is type(scope)
        return search_room(value, lambda _: evidence) if isinstance(value, RoomPoint) else analyze(value, evidence)

    before = recognize(request)
    callback = Mock(side_effect=recognize)
    trial = exclusion_trial(before, request, "A/7", evidence, callback)
    assert callback.call_args.args[0].excluded_sources == ["B/7", "A/7"]
    assert trial.status == "candidate" and trial.before.area_mm2 is None
    assert trial.after.area_mm2 == 24_000_000 and not trial.boundary_changed and not trial.openings_changed
    assert trial.before.doors_mm == trial.after.doors_mm == pytest.approx([900])
    assert trial.before.windows_mm == trial.after.windows_mm == pytest.approx([1400])
    assert request.excluded_sources == ["B/7"] and before == recognize(request) and len(evidence.walls) == 12


def test_unresolved_and_capacity():
    """剩余内环不能连带排除，目标不明或数量达限时不发起重算。"""
    evidence = example()
    evidence.walls.extend(furniture("B/7", 4200))
    before = analyze(SCOPE, evidence)
    trial = exclusion_trial(before, SCOPE, "A/7", evidence, lambda scope: analyze(scope, evidence))
    assert trial.status == "conflict" and trial.after is None and trial.boundary_changed is None
    assert trial.issues[0].sources == ["B/7"] and "BOUNDARY_CONFLICT" in trial.notices
    callback = Mock()
    assert exclusion_trial(before, SCOPE, "7", evidence, callback).status == "unavailable"
    full = SCOPE.model_copy(update={"excluded_sources": [str(i) for i in range(MAX_EXCLUSIONS)]})
    assert exclusion_trial(before, full, "A/7", evidence, callback).status == "limit"
    callback.assert_not_called()


@pytest.mark.parametrize("kind", ["wall", "column", "door", "label"])
def test_structural_evidence(kind):
    """即使有家具建议，接入其他墙段、柱边、门窗或包含房名都不应自动提示采纳。"""
    evidence = example()
    if kind == "wall":
        evidence.walls.append(Wall(start=(1600.5, 750), end=(2400, 750), source="wall"))
    if kind == "column":
        evidence.columns.append(Column("column", ((1200, 500), (1600, 500), (1600, 900), (1200, 900), (1200, 500))))
    if kind == "door":
        evidence.symbols.append(Symbol("door", Bounds(min=(1600, 600), max=(1600, 800)), "door"))
    if kind == "label":
        evidence.labels.append(("井道", (1400, 700), "text"))
    before = analyze(SCOPE, evidence)
    callback = Mock()
    trial = exclusion_trial(before, SCOPE, "A/7", evidence, callback)
    assert trial.status == "structure" and trial.blocking_source == ("text" if kind == "label" else kind)
    callback.assert_not_called()


@pytest.mark.parametrize("change", ["shift", "source", "boundary", "labels"])
def test_changed_geometry(change):
    """同宽洞口移位、来源变化、外框扩大和剩余多房名都不能直接推荐排除。"""
    evidence = example()
    before = analyze(SCOPE, evidence)
    other = replace(evidence, symbols=evidence.symbols.copy())
    if change == "shift":
        other.symbols[0] = Symbol("door", Bounds(min=(2400, 0), max=(3300, 0)), "D")
    elif change == "source":
        other.symbols[0] = replace(other.symbols[0], source="D2")
    elif change == "boundary":
        other.walls = rectangle(6000, 4050) + furniture("A/7", 1200)
    else:
        other.labels = [("客厅", (1000, 2000), "L1"), ("卧室", (3300, 2000), "L2")]
    trial = exclusion_trial(before, SCOPE, "A/7", evidence, lambda scope: analyze(scope, other))
    assert trial.status == ("conflict" if change == "labels" else "changed")
    assert trial.boundary_changed == (change == "boundary")
    assert trial.openings_changed == (change in {"source", "shift"})
