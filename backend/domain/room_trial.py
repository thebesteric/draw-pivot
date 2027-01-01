"""单实例家具排除试算。只返回几何对照，不生成保存请求或替换原候选。"""

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field
from shapely import LineString, Polygon, box
from shapely import Point as Position

from backend.domain.room import MAX_EXCLUSIONS, BoundaryIssue, RoomPoint, RoomResult, RoomScope, RoomShape
from backend.domain.room_recognition import Evidence, annotate, containing_faces, wall_geometry
from backend.domain.room_walls import WallTolerance, prepare_walls

type OpeningSegments = dict[tuple[str, tuple[tuple[int, int], ...], tuple[str, ...]], float]


class TrialProfile(BaseModel):
    """仅用于对照的外轮廓与洞口，不把带内环的原始外框当作净面积。"""

    corners: int = Field(description="外轮廓的顶点数")
    area_mm2: float | None = Field(description="识别得到的净面积，单位平方毫米，原始冲突或无法计算时为空")
    doors_mm: list[float] = Field(description="门洞宽度清单，单位毫米")
    windows_mm: list[float] = Field(description="窗洞宽度清单，单位毫米")


class ExclusionTrial(BaseModel):
    """单个内环的几何试算及不能引导采纳的原因。"""

    status: Literal["candidate", "structure", "limit", "conflict", "changed", "unavailable"] = Field(
        description="试算状态，分别为可人工核对、存在结构线索、排除数量达限、仍有冲突、轮廓或门窗变化、无法可靠试算"
    )
    before: TrialProfile | None = Field(default=None, description="原外轮廓与门窗参考，未试算时为空")
    after: TrialProfile | None = Field(default=None, description="只排除指定实例后的候选，未形成边界时为空")
    boundary_changed: bool | None = Field(default=None, description="外轮廓是否发生变化，无可比轮廓时为空")
    openings_changed: bool | None = Field(default=None, description="门窗类型、位置或来源是否变化，无可比轮廓时为空")
    blocking_source: str | None = Field(default=None, description="阻止试算的首个墙、柱、门窗或房名实例路径，无结构线索时为空")
    issues: list[BoundaryIssue] = Field(default_factory=list, description="试算后仍需复核的边界证据，未试算时为空")
    notices: list[str] = Field(default_factory=list, description="试算后的识别提示，包括未形成可靠候选的原因")


def structural_contact(result: RoomResult, source: str, evidence: Evidence, tolerance: WallTolerance) -> str | None:
    """复核对象已通过单实例闭环校验。实体内或容差内有墙、柱、门窗或房名时保留人工判断。"""
    footprint = Polygon([wall.start for wall in result.walls if wall.source == source])
    distance = tolerance.distance
    # 只看当前有效墙段。独立柱未必参与构面，仍须从原始证据核验。
    for wall in result.walls:
        if wall.source != source and footprint.distance(LineString([wall.start, wall.end])) <= distance:
            return wall.source
    for column in evidence.columns:
        if footprint.distance(Polygon(column.points)) <= distance:
            return column.source
    for symbol in evidence.symbols:
        if footprint.distance(box(*symbol.bounds.min, *symbol.bounds.max)) <= distance:
            return symbol.source
    for shaft in evidence.shafts:
        if footprint.distance(box(*shaft.bounds.min, *shaft.bounds.max)) <= distance:
            return shaft.source
    return next((key for _, point, key in evidence.labels if footprint.covers(Position(point))), None)


def opening_segments(shape: RoomShape, refs: list[list[str]], tolerance: WallTolerance) -> OpeningSegments:
    """按无方向端点、类型与来源比较洞口，避免边号变化误报，保留同宽洞口移位的差异。"""
    segments = {}
    for opening, sources in zip(shape.openings, refs, strict=True):
        a, b = shape.boundary[opening.edge], shape.boundary[(opening.edge + 1) % len(shape.boundary)]
        line = LineString([a, b])
        points = [line.interpolate(t, normalized=True) for t in (opening.start, opening.end)]
        ends = tuple(sorted((tolerance.cell(p.x), tolerance.cell(p.y)) for p in points))
        segments[opening.kind, ends, tuple(sorted(sources))] = line.length * (opening.end - opening.start)
    return segments


def profile(shape: RoomShape, segments: OpeningSegments, area: float | None, scale: float) -> TrialProfile:
    """仅使用识别器给出的净面积，冲突时不能用外框面积代填。"""
    return TrialProfile(
        corners=len(shape.boundary),
        area_mm2=area,
        doors_mm=sorted(width * scale for (kind, _, _), width in segments.items() if kind == "door"),
        windows_mm=sorted(width * scale for (kind, _, _), width in segments.items() if kind == "window"),
    )


def exclusion_trial(
    original: RoomResult,
    request: RoomPoint | RoomScope,
    source: str,
    evidence: Evidence,
    recognize: Callable[[RoomPoint | RoomScope], RoomResult],
) -> ExclusionTrial:
    """从已核对原始选区的证据恢复外框，只在新请求中追加一个实例，保留所有既有排除项。"""
    if not original.to_mm or not any(target.source == source for target in original.review_targets):
        return ExclusionTrial(status="unavailable")
    if len(request.excluded_sources) >= MAX_EXCLUSIONS:
        return ExclusionTrial(status="limit")
    scope = original.scope
    scale = original.to_mm[0]
    tolerance = WallTolerance.for_scope(scope, scale)
    blocking = structural_contact(original, source, evidence, tolerance)
    if blocking is not None:
        return ExclusionTrial(status="structure", blocking_source=blocking)

    # 原有内环冲突没有可保存的边界。仅为对照恢复其外环，不放宽正常识别的拒绝规则。
    prepared = prepare_walls(original.walls, evidence.symbols, tolerance)
    region = box(*scope.selection.min, *scope.selection.max)
    center = Position(scope.seed) if scope.seed else region.centroid
    faces = containing_faces(wall_geometry(prepared, tolerance), region, center, tolerance)
    if len(faces) != 1 or not faces[0].interiors:
        return ExclusionTrial(status="unavailable")
    exterior = list(faces[0].simplify(0).exterior.coords)[:-1]
    if len(exterior) > 128:
        return ExclusionTrial(status="unavailable")
    outer = RoomShape(boundary=exterior)
    warnings = []
    _, refs, _ = annotate(outer, evidence, prepared.symbols, tolerance.distance, True, warnings)
    if warnings:
        return ExclusionTrial(status="unavailable")
    before = opening_segments(outer, refs, tolerance)
    trial_input = request.model_copy(update={"excluded_sources": [*request.excluded_sources, source]})
    result = recognize(trial_input)
    trial = ExclusionTrial(status="conflict", before=profile(outer, before, original.area_mm2, scale), issues=result.issues, notices=result.notices)
    if not result.shape.boundary or result.area_mm2 is None:
        return trial
    after = opening_segments(result.shape, result.opening_sources, tolerance)
    trial.after = profile(result.shape, after, result.area_mm2, scale)
    trial.boundary_changed = not Polygon(exterior).equals(Polygon(result.shape.boundary))
    trial.openings_changed = before.keys() != after.keys()
    # 成功构面不等于证据充足。多房名、分隔或洞口冲突仍交由原人工入口处理。
    if trial.boundary_changed or trial.openings_changed:
        trial.status = "changed"
    elif not ({"MULTIPLE_NAMES", "OPENING_LIMIT"} & set(result.notices)) and not any(
        issue.code in {"INNER_RING", "PARTITION", "LABELS", "GAP", "ENDPOINT", "CONFLICT"} for issue in result.issues
    ):
        trial.status = "candidate"
    return trial
