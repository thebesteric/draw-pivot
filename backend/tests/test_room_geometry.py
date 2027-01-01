"""使用固定坐标验算空间检索、并发缓存和墙线容差，不依赖外部转换器。"""

import itertools
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from time import time
from unittest.mock import patch

import pytest

from backend.adapters.cad.mock import MockCadAdapter
from backend.adapters.cad.room import LIMIT, RoomIndex
from backend.core.config import Settings
from backend.domain.cad import Bounds, CadLayer, EntityStyle
from backend.domain.room import Calibration, RoomScope, Wall
from backend.domain.room_recognition import Evidence, RoomError, Symbol, analyze
from backend.domain.room_walls import WallTolerance, prepare_walls
from backend.schemas.cad import CadPreview, SvgEntity
from backend.services.preview_cache import PreviewCache
from backend.storage.preview_cache import CachedPreview


def selection() -> RoomScope:
    """预留少量边缘，方便验证超出选区的多段线和外部比例标定。"""
    return RoomScope(sha256="a" * 64, selection=Bounds(min=(-2, -2), max=(5002, 4002)), unit="mm")


def drawing() -> CadPreview:
    """构造文字、曲墙、跨区折线、冻结块和选区外标定线。"""
    pen = {"color": "#112233", "linetype": "Continuous", "weight_mm": 0.1}
    preview = CadPreview(
        report=MockCadAdapter().inspect("rooms"),
        layers=[CadLayer(**pen, name="隐藏块", off=False, frozen=True, locked=False)],
        styles=[EntityStyle(**pen, layers=("0",)), EntityStyle(**pen, layers=("0", "隐藏块"))],
        entities=[],
    )

    def add(key, layer, kind, lo, hi, path="", style=0, text=None):
        """按指定的源图顺序生成最小预览实体。"""
        preview.entities.append(
            SvgEntity(id=key, handle=key, layer=layer, style_id=style, kind=kind, bounds=Bounds(min=lo, max=hi), path=path, text=text)
        )

    add("B/1", "墙体", "LWPOLYLINE", (0, 0), (9000, 4000), "M0,0L5000,0L9000,0L9000,4000")
    add("A/2", "WALL", "LINE", (0, 0), (0, 4000), "M0,0 0,4000")
    add("A/3", "A-WALL", "LINE", (10, 0), (10, 4000), "M10,0 10,4000", style=1)
    add("A/4", "家具", "LINE", (200, 0), (200, 4000), "M200,0 200,4000")
    add("D", "DOOR", "ARC", (500, 0), (1400, 900))
    add("T", "DIM_LEAD", "TEXT", (100, 200), (100, 200), text="小包厢")
    add("C", "墙", "ARC", (7000, 0), (8000, 10))
    add("L", "标定", "LINE", (7000, 5000), (7300, 5400), "M7000,5000 7300,5400")
    return preview


def test_index_scope_and_isolation():
    """验证边界相切、稳定顺序、可见性、标定和独立证据副本。"""
    preview = drawing()
    original = preview.model_dump_json()
    index = RoomIndex(preview)
    scope = selection()
    scope.unit = "custom"
    scope.calibration = Calibration(entity_id="L", length_mm=1000)
    evidence = index.collect(scope)
    assert evidence.reference_length == 500
    assert [wall.source for wall in evidence.walls] == ["B/1", "B/1", "A/2"]
    assert not evidence.curved and evidence.labels == [("小包厢", (100, 200), "T")]
    assert [symbol.source for symbol in evidence.symbols] == ["D"]
    evidence.walls[0].start = (99, 99)
    evidence.symbols[0].bounds.min = (99, 99)
    assert index.collect(scope).walls[0].start == (0, 0)
    assert index.collect(scope).symbols[0].bounds.min == (500, 0)
    scope.selection = Bounds(min=(8000, 10), max=(8800, 55))
    other = index.collect(scope)
    assert other.curved and not other.walls and not other.labels and not other.symbols
    assert original == preview.model_dump_json()


def test_limits_apply_to_selection():
    """远处过密和超长路径不阻止局部分析，命中选区时仍执行资源限制。"""
    preview = drawing()
    preview.entities = [preview.entities[1]] * (LIMIT + 1)
    index = RoomIndex(preview)
    with pytest.raises(RoomError, match="ROOM_TOO_DENSE"):
        index.collect(selection())
    away = selection()
    away.selection = Bounds(min=(8000, 0), max=(8100, 100))
    assert not index.collect(away).walls
    preview.entities = [preview.entities[0].model_copy(update={"path": "M0,0" + " 0,1" * 25000})]
    index = RoomIndex(preview)
    with pytest.raises(RoomError, match="ROOM_TOO_DENSE"):
        index.collect(selection())
    assert not index.collect(away).walls
    preview.entities = []
    assert not RoomIndex(preview).collect(selection()).walls


def test_index_cache_lifecycle():
    """同键并发只创建一次，刷新、过期、版本隔离和关闭缓存均重新构建。"""
    entry = CachedPreview(drawing(), "v1", 1000, time() + 3600)
    cache = PreviewCache(Settings())
    with patch("backend.services.preview_cache.RoomIndex", wraps=RoomIndex) as build, ThreadPoolExecutor(max_workers=6) as workers:
        results = list(workers.map(cache.room_index, [entry] * 12))
        assert build.call_count == 1 and all(item is results[0] for item in results)
    assert cache.room_index(replace(entry, etag="other")) is not results[0]
    assert cache.room_index(replace(entry, expires=entry.expires + 1)) is not results[0]
    expired = replace(entry, expires=time() - 1)
    assert cache.room_index(expired) is not cache.room_index(expired)
    for opts in ({"cad_cache_enabled": False}, {"cad_cache_memory_mb": 0}, {"cad_room_index_memory_mb": 0}):
        disabled = PreviewCache(Settings(**opts))
        assert disabled.room_index(entry) is not disabled.room_index(entry)
    with patch("backend.services.preview_cache.RoomIndex", side_effect=ValueError("Invalid wall path.")), pytest.raises(ValueError):
        cache.room_index(replace(entry, etag="retry"))
    assert cache.room_index(replace(entry, etag="retry")).collect(selection()).walls


def rectangle(gap: float, offset: float = 0.0) -> Evidence:
    """底边由反向、交叠、重复的墙线组成，净宽和进深均带小数。"""
    width, depth = 5000.25, 4000.125
    lines = [
        ((0, 0), (1500, 0)),
        ((2000, 0), (1200, 0)),
        ((1500, 0), (0, 0)),
        ((2000 + gap, offset), (width, offset)),
        ((width, 0), (width, depth)),
        ((width, depth), (0, depth)),
        ((0, depth), (0, 0)),
    ]
    return Evidence(walls=[Wall(start=a, end=b, source=str(i)) for i, (a, b) in enumerate(lines)])


@pytest.mark.parametrize("gap", [0, 0.2, 1.0])
def test_repair_and_provenance(gap):
    """合并后保留全部原始证据和亚毫米坐标，按需提示微缝修复。"""
    scope, evidence = selection(), rectangle(gap)
    before = [w.model_dump() for w in evidence.walls]
    prepared = prepare_walls(evidence.walls, [], WallTolerance.for_scope(scope, 1))
    repaired = prepared.repaired
    assert len(prepared.lines) == 4 and repaired == (gap > 0)
    result = analyze(scope, evidence)
    assert result.rules_version == "room-4"
    assert result.area_mm2 == pytest.approx(5000.25 * 4000.125, abs=0.001)
    assert ("WALL_GAP_CLOSED" in result.notices) == repaired
    assert ["0", "1", "2", "3"] in result.edge_sources
    assert [w.model_dump() for w in result.walls] == before
    assert result == analyze(scope, evidence)


def test_gap_safety_and_units():
    """超限、错位和无比例的缺口不得补齐，自定义比例按真实毫米判断。"""
    scope = selection()
    assert "WALL_GAP_CLOSED" not in analyze(scope, rectangle(1e-8)).notices
    for evidence in [rectangle(1.001), rectangle(0.5, offset=0.2), rectangle(900)]:
        assert "OPEN_BOUNDARY" in analyze(scope, evidence).notices
    scope.unit = None
    assert "OPEN_BOUNDARY" in analyze(scope, rectangle(0.1)).notices
    scope.unit = "custom"
    scope.calibration = Calibration(entity_id="L", length_mm=2000)
    evidence = rectangle(0.5)
    evidence.reference_length = 1000
    assert "WALL_GAP_CLOSED" in analyze(scope, evidence).notices
    scope.calibration.length_mm = 2100
    assert "OPEN_BOUNDARY" in analyze(scope, evidence).notices


def test_metric_scale_and_manual_boundary():
    """用米制 L 形房间验证面积换算和竖向补缝，手工确认时保留原始坐标。"""
    scope = RoomScope(sha256="a" * 64, unit="m", selection=Bounds(min=(-0.1, -0.1), max=(6.1, 4.1)))
    points = [(0, 0), (6, 0), (6, 2.5), (4, 2.5), (4, 4), (0, 4), (0, 2), (0, 1.9992), (0, 0)]
    walls = [Wall(start=a, end=b, source=str(i)) for i, (a, b) in enumerate(itertools.pairwise(points)) if i != 6]
    evidence = Evidence(walls=walls)
    result = analyze(scope, evidence)
    assert "WALL_GAP_CLOSED" in result.notices and result.area_mm2 == pytest.approx(21_000_000)
    assert len(result.shape.boundary) == 6
    result.shape.name = "手工修订"
    result.shape.boundary[result.shape.boundary.index((0, 0))] = (0.0000004, 0)
    corrected = analyze(scope, evidence, result.shape)
    assert corrected.shape.boundary == result.shape.boundary
    assert "WALL_GAP_CLOSED" not in corrected.notices


def test_opening_and_sloped_wall():
    """垂直门扇不能补横墙，匹配的洞口能闭合，斜墙与交点保留原几何。"""
    scope, evidence = selection(), rectangle(900)
    evidence.symbols = [Symbol("door", Bounds(min=(2000, 0), max=(2900, 1200)), "D")]
    assert "OPEN_BOUNDARY" in analyze(scope, evidence).notices
    evidence.symbols = [Symbol("door", Bounds(min=(2000, 0), max=(2900, 900)), "D")]
    result = analyze(scope, evidence)
    assert result.opening_sources == [["D"]] and "WALL_GAP_CLOSED" not in result.notices
    evidence.walls.append(Wall(start=(4000, -1), end=(3000, 4001), source="slope"))
    cut = analyze(scope, evidence)
    assert 0 < cut.area_mm2 < result.area_mm2 and ["slope"] in cut.edge_sources
