"""从图纸墙网和名称发现室内点，逐间用相同的单间规则核验。"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from math import isclose

from pydantic import UUID7, BaseModel, Field, model_validator
from shapely import Point as Position
from shapely import Polygon, STRtree, box, get_parts, line_merge
from shapely.ops import polygonize

from backend.domain.cad import Bounds
from backend.domain.room import DrawingBasis, Point, ReviewTarget, RoomPoint, RoomScope, RoomShape
from backend.domain.room_plans import PlanEvidence, PlanRequest, detect_plans
from backend.domain.room_recognition import Evidence, RoomError, has_door, scale_for, wall_geometry
from backend.domain.room_review_groups import ReviewGroups
from backend.domain.room_screening import CLEARANCE_MM, undersized
from backend.domain.room_search import search_room
from backend.domain.room_walls import WallTolerance, prepare_walls

MAX_PROBES = 256
MAX_DEPTH = 6


class BatchRequest(DrawingBasis, extra="forbid"):
    """扫描同一主图的一处范围，单间排除记录不能应用到全图。"""

    group_id: UUID7 | None = Field(default=None, description="目标分组编号，仅无分组时可省略")
    selection: Bounds | None = Field(default=None, description="完整包含候选的源图范围，省略时扫描整图")

    @model_validator(mode="after")
    def validate_bounds(self):
        """拒绝无效范围，避免把退化选区当成整图。"""
        if self.selection:
            self.scope(self.selection)
        return self

    def scope(self, bounds: Bounds) -> RoomScope:
        """为每个独立窗口构造无排除项的证据查询。"""
        return RoomScope(sha256=self.sha256, unit=self.unit, calibration=self.calibration, selection=bounds)


class BatchItem(BaseModel):
    """只提供预览所需的坐标和摘要，校正时按点重新获取证据。"""

    seed: Point = Field(description="可供单间复核的源图坐标")
    bounds: Bounds = Field(description="房间边界或待复核区域的定位范围")
    name: str = Field(description="候选房名或待复核文字，缺失时为空字符串")
    shape: RoomShape | None = Field(default=None, description="单间核验通过的轮廓与门窗，未闭合时为空")
    area_mm2: float | None = Field(default=None, description="识别净面积，单位平方毫米，未识别时为空")
    label_hints: list[str] = Field(default_factory=list, description="边界中相互冲突的房名原文，不自动认定其中任意一个")
    checks: list[str] = Field(default_factory=list, description="候选轮廓实际采用的墙柱、门窗或接缝线索，详情在单间复核中读取")
    review_sources: list[str] = Field(default_factory=list, max_length=8, description="指向本轮复核对象的完整实例路径，未关联时为空")
    reason: str | None = Field(default=None, description="待复核原因码，普通候选为空")


class BatchResult(BaseModel):
    """一次只读扫描的候选及待定位区域。"""

    selection: Bounds = Field(description="实际扫描的源图范围")
    items: list[BatchItem] = Field(default_factory=list, description="按区域去重的候选及待复核项")
    review_groups: list[list[int]] = Field(default_factory=list, description="本轮重复疑点组，每组按顺序引用 items 的零基下标，单点不列入")
    review_targets: dict[str, ReviewTarget] = Field(default_factory=dict, description="仅在当前主图和分组的本次扫描内按实例路径去重的复核对象")
    existing_count: int = Field(default=0, description="同楼层同方案内跳过的已确认房间数")
    truncated: bool = Field(default=False, description="是否因资源限制未能完整扫描")


@dataclass(frozen=True)
class Probe:
    """定位依据来自真实墙面、开口墙链或房名，不用选框边沿补墙。"""

    seed: Point
    region: Polygon
    name: str = ""
    dense: bool = False


def discover(scope: RoomScope, collect: Callable[[RoomScope], Evidence], scale: float, depth: int = 0) -> Iterator[Probe]:
    """密集图按长边递归分区，交叠采样以保留跨分区的完整闭合面。"""
    region = box(*scope.selection.min, *scope.selection.max)
    tolerance = WallTolerance.for_scope(scope, scale)
    try:
        evidence = collect(scope).connected(scale, [])
        prepared = prepare_walls(evidence.walls, evidence.symbols, tolerance)
        network = wall_geometry(prepared, tolerance)
    except RoomError as exc:
        if str(exc) != "ROOM_TOO_DENSE":
            raise
        low, high = list(scope.selection.min), list(scope.selection.max)
        axis = int(high[1] - low[1] > high[0] - low[0])
        width = high[axis] - low[axis]
        if depth >= MAX_DEPTH or width * scale <= 1000:
            yield Probe(region.centroid.coords[0], region, dense=True)
            return
        for side in (0, 1):
            start, end = low.copy(), high.copy()
            if side:
                start[axis] += width * 0.4
            else:
                end[axis] -= width * 0.4
            child = scope.model_copy(update={"selection": Bounds(min=start, max=end)})
            yield from discover(child, collect, scale, depth + 1)
        return

    labels = {p: text for text, p, _ in evidence.labels if region.covers(Position(p))}
    # 图纸文字很多时先按空间位置筛选，避免每个小墙面都遍历所有房名。
    positions = list(labels)
    label_tree = STRtree([Position(p) for p in positions])

    def take_labels(area: Polygon) -> list[tuple[Point, str]]:
        """沿用源图顺序，每条文字在本分区只分配一次。"""
        return [(p, labels.pop(p)) for i in sorted(label_tree.query(area, predicate="contains")) if (p := positions[i]) in labels]

    # 无房名也要发现独立房间。向内收缩后取面内点，避免凹多边形的质心落到墙外。
    for face in polygonize(network):
        if not region.intersects(face):
            continue
        names = take_labels(face)
        inner = face.buffer(-CLEARANCE_MM / scale)
        # 保留有明确门洞的小间供人工核对，点选仍执行面积下限。避开无净宽的墙带和柱体。
        if not names and undersized(face, inner, scale) and (inner.is_empty or not has_door(face.simplify(0), prepared, tolerance)):
            continue
        point = (inner if not inner.is_empty else face).representative_point().coords[0]
        if names and face.boundary.distance(Position(names[0][0])) > tolerance.distance:
            point = names[0][0]
        yield Probe(point, face, names[0][1] if len(names) == 1 else "")

    # 只定位能围出房间尺度的断开墙链，绝不沿包围盒补齐缺口。
    for chain in get_parts(line_merge(network)):
        if chain.is_closed or len(chain.coords) < 4 or not region.covers(chain):
            continue
        envelope = chain.envelope
        if undersized(envelope, envelope.buffer(-CLEARANCE_MM / scale), scale):
            continue
        if Position(chain.coords[0]).distance(Position(chain.coords[-1])) > 3000 / scale:
            continue
        names = take_labels(envelope)
        if names:
            for p, text in names:
                yield Probe(p, envelope, text)
        else:
            yield Probe(envelope.centroid.coords[0], envelope)

    for p, text in labels.items():
        yield Probe(p, Position(p).buffer(1500 / scale).envelope, text)


def bounds_of(region: Polygon) -> Bounds:
    """转换为前端可定位的源图矩形。"""
    x, y, right, top = region.bounds
    return Bounds(min=(x, y), max=(right, top))


def scan_rooms(
    request: BatchRequest,
    drawing: Bounds | None,
    collect: Callable[[RoomScope], Evidence],
    reference_length: float | None,
    existing: list[RoomShape],
    expected_scale: float | None = None,
    *,
    plan_evidence: Callable[[], PlanEvidence] | None = None,
) -> BatchResult:
    """只读枚举目标分组的可用候选，局部重叠留给设计师逐间判断。"""
    selection = request.selection or drawing
    if selection is None:
        raise RoomError("ROOM_BOUNDARY")
    scope = request.scope(selection)
    scale = scale_for(scope, Evidence(reference_length=reference_length))
    if not scale:
        raise RoomError("ROOM_UNIT")
    if expected_scale and not isclose(scale, expected_scale, rel_tol=1e-9):
        raise RoomError("SCOPE_SCALE")
    window = box(*selection.min, *selection.max)
    # 只允许千分之一毫米的构面网格误差，不让选择框截断的房间进入候选。
    coverage = window.buffer(WallTolerance.for_scope(scope, scale).grid)
    tree = STRtree([Polygon(shape.boundary) for shape in existing])
    skipped = set()
    seeds = set()
    seen = set()
    found = set()
    result = BatchResult(selection=selection)
    reviews = ReviewGroups(scale)
    for probe in discover(scope, collect, scale):
        # 分区交界处可能同时发现完整闭合面和同位置文字，先合并种子，核验后再按轮廓去重。
        if not window.covers(Position(probe.seed)):
            continue
        key = probe.region.normalize().wkb
        if key in seen or probe.seed in seeds:
            continue
        if len(seen) >= MAX_PROBES:
            result.truncated = True
            break
        seen.add(key)
        seeds.add(probe.seed)
        item = BatchItem(seed=probe.seed, bounds=bounds_of(probe.region.intersection(window)), name=probe.name)
        try:
            if probe.dense:
                raise RoomError("ROOM_TOO_DENSE")
            point = RoomPoint(sha256=scope.sha256, unit=scope.unit, calibration=scope.calibration, point=probe.seed)
            single = search_room(point, collect, reference_length)
        except RoomError as exc:
            if str(exc) != "ROOM_TOO_DENSE":
                raise
            result.truncated = True
            item.reason = "ROOM_TOO_DENSE"
            single = None
        else:
            if not single.shape.boundary:
                item.label_hints = [issue.label for issue in single.issues if issue.code == "LABELS" and issue.label]
                if item.label_hints:
                    item.name = ""
                item.reason = next((code for code in single.notices if code.startswith("POINT_")), "COMPLEX_BOUNDARY")
            else:
                face = Polygon(single.shape.boundary)
                signature = face.normalize().wkb
                if signature in found or not coverage.covers(face):
                    continue
                found.add(signature)
                item.bounds = bounds_of(face)
                item.checks = list(dict.fromkeys(i.code for i in single.issues))
                item.shape, item.area_mm2, item.name = single.shape, single.area_mm2, single.shape.name
                # 共墙不算相交。仅跳过几乎完全一致的轮廓，人工改过的相邻边界不能静默合并。
                for index in tree.query(face):
                    saved = tree.geometries[index]
                    overlap = saved.intersection(face).area
                    if overlap >= 0.98 * (saved.area + face.area - overlap):
                        skipped.add(index)
                        break
                    if overlap > 0:
                        item.reason = "ROOM_OVERLAP"
                else:
                    result.items.append(item)
                continue
        # 已经人工校正过的房间可能仍含误分层图元，失败点不重复报为未识别。
        matches = tree.query(Position(probe.seed), predicate="within")
        if len(matches) and not probe.dense:
            skipped.update(matches)
        else:
            # 跳过已确认区域后再登记实例。多个定位点共享同一复核目标，各自的种子及冲突原因保持独立。
            if single is not None:
                for target in single.review_targets:
                    result.review_targets.setdefault(target.source, target)
                    item.review_sources.append(target.source)
                reviews.add(len(result.items), item.seed, item.bounds, item.reason, item.name, single)
            result.items.append(item)
    result.existing_count = len(skipped)
    # 选区和整图均按同一主图墙网划分平面。缺少全图证据时宁可保留原清单。
    if drawing and plan_evidence and reviews.repeated():
        basis = PlanRequest(sha256=request.sha256, unit=request.unit, calibration=request.calibration)
        plans = detect_plans(basis, drawing, plan_evidence(), reference_length)
        result.review_groups = reviews.resolve(plans)
    return result
