from datetime import UTC, datetime
from math import isclose
from uuid import UUID

from anyio import to_thread
from shapely import Polygon, STRtree
from shapely.errors import GEOSException

from backend.domain.room import RoomPoint, RoomResult, RoomScope, RoomShape
from backend.domain.room_batch import BatchRequest, BatchResult, scan_rooms
from backend.domain.room_plans import PlanRegion, PlanRequest, PlanResult, detect_plans
from backend.domain.room_recognition import RoomError, analyze
from backend.domain.room_search import search_room
from backend.domain.room_trial import ExclusionTrial, exclusion_trial
from backend.schemas.room import (
    GroupBasis,
    GroupEdit,
    GroupInput,
    GroupView,
    Overlap,
    PlanReviewInput,
    RoomCatalog,
    RoomChange,
    RoomConfirm,
    RoomDetail,
)
from backend.schemas.room_vision import VisionRequest, VisionReview
from backend.services.cad_service import CadService
from backend.services.errors import Conflict, InvalidMaterial, NotFound
from backend.services.preview_cache import PreviewCache
from backend.services.room_vision import VisionReviews
from backend.storage.preview_cache import CachedPreview
from backend.storage.schema import DrawingScope, PlanReview, ProjectRoom


def evaluate(cache: PreviewCache, entry: CachedPreview, scope: RoomScope | RoomPoint, shape: RoomShape | None) -> RoomResult:
    """在线程中按点或选区分析，复用一次原件校验和索引，隔离几何引擎的内部错误。"""
    if entry.drawing.report.source_sha256 != scope.sha256:
        raise Conflict("ROOM_STALE", "Drawing checksum has changed.")
    try:
        index = cache.room_index(entry)
        if isinstance(scope, RoomPoint):
            length = index.reference_length(scope.calibration.entity_id) if scope.calibration else None
            return search_room(scope, index.collect, length)
        return analyze(scope, index.collect(scope), shape)
    except RoomError as exc:
        raise InvalidMaterial(str(exc), "Invalid room analysis input.") from exc
    except (GEOSException, ArithmeticError, ValueError) as exc:
        raise InvalidMaterial("ROOM_BOUNDARY", "Room geometry cannot be evaluated.") from exc


def evaluate_trial(cache: PreviewCache, entry: CachedPreview, request: VisionRequest, original: RoomResult) -> ExclusionTrial:
    """仅使用本次已校验的预览做试算，计算失败时仍允许查看原始疑点与模型依据。"""

    def recognize(scope: RoomPoint | RoomScope) -> RoomResult:
        """沿用原点选扩圈、框选和手动排除校验，不复用其他选区的结果。"""
        return evaluate(cache, entry, scope, None)

    try:
        evidence = cache.room_index(entry).collect(original.scope)
        return exclusion_trial(original, request.scope, request.source, evidence, recognize)
    except (InvalidMaterial, GEOSException, ArithmeticError, ValueError):
        return ExclusionTrial(status="unavailable")


def evaluate_plans(cache: PreviewCache, entry: CachedPreview, request: PlanRequest) -> PlanResult:
    """在同一预览版本上计算比例与平面留白，避免向接口暴露内部几何错误。"""
    if entry.drawing.report.source_sha256 != request.sha256:
        raise Conflict("ROOM_STALE", "Drawing checksum has changed.")
    try:
        index = cache.room_index(entry)
        length = index.reference_length(request.calibration.entity_id) if request.calibration else None
        return detect_plans(request, entry.drawing.report.bounds_source, index.plan_evidence(), length)
    except RoomError as exc:
        raise InvalidMaterial(str(exc), "Invalid plan detection input.") from exc
    except (ArithmeticError, ValueError) as exc:
        raise InvalidMaterial("ROOM_BOUNDARY", "Drawing regions cannot be evaluated.") from exc


def evaluate_batch(
    cache: PreviewCache, entry: CachedPreview, request: BatchRequest, existing: list[RoomShape], expected_scale: float | None
) -> BatchResult:
    """在线程中复用同一份已校验的预览和空间索引，避免逐间读取文件。"""
    if entry.drawing.report.source_sha256 != request.sha256:
        raise Conflict("ROOM_STALE", "Drawing checksum has changed.")
    try:
        index = cache.room_index(entry)
        length = index.reference_length(request.calibration.entity_id) if request.calibration else None
        return scan_rooms(
            request, entry.drawing.report.bounds_source, index.collect, length, existing, expected_scale, plan_evidence=index.plan_evidence
        )
    except RoomError as exc:
        if str(exc) == "SCOPE_SCALE":
            raise Conflict("SCOPE_SCALE", "Inconsistent drawing scale.") from exc
        raise InvalidMaterial(str(exc), "Invalid batch recognition input.") from exc
    except (GEOSException, ArithmeticError, ValueError) as exc:
        raise InvalidMaterial("ROOM_BOUNDARY", "Room geometry cannot be evaluated.") from exc


def detail(row: ProjectRoom) -> RoomDetail:
    """把持久化快照还原为可独立编辑的房间。"""
    return RoomDetail(id=row.id, group_id=row.scope_id, version=row.version, result=RoomResult.model_validate(row.snapshot))


def require_group[T: (DrawingScope, GroupView)](groups: dict[UUID, T], group_id: UUID | None) -> T:
    """只接受当前项目当前文件实际包含的分组编号。"""
    if group_id not in groups:
        raise NotFound("SCOPE_NOT_FOUND", "Drawing group not found.")
    return groups[group_id]


def same_plan(group: DrawingScope | GroupView, target: DrawingScope | GroupInput) -> bool:
    """区域边界不能隔离同层同方案的重复面积，独立楼层及备选方案互不干扰。"""
    return (group.floor, group.scheme) == (target.floor, target.scheme)


def clear_empty_basis(group: DrawingScope, rows, room_id: UUID) -> None:
    """最后一个房间移走后释放分组比例，后续可使用新标定。"""
    if not any(r.id != room_id and r.group_id == group.id for r in rows):
        group.basis = None


def groups_overlap(moving, others) -> bool:
    """分组跨楼层或方案移动时通过空间索引筛选，接触墙边不计为重叠。"""
    tree = STRtree([Polygon(r.shape["boundary"]) for r in others])
    for row in moving:
        polygon = Polygon(row.shape["boundary"])
        if any(polygon.relate_pattern(tree.geometries[i], "T********") for i in tree.query(polygon)):
            return True
    return False


def find_overlaps(result: RoomResult, others) -> list[Overlap]:
    """在共同的源图坐标求交集，排除自身及共墙接触，按当前房间比例展示重叠面积。"""
    target = Polygon(result.shape.boundary)
    conflicts = []
    for row in others:
        candidate = Polygon(row.shape["boundary"])
        if target.intersects(candidate):
            area = target.intersection(candidate).area * result.to_mm[0] ** 2
            if area > 0:
                conflicts.append(Overlap(id=row.id, version=row.version, name=row.shape["name"], area_mm2=area))
    return conflicts


class RoomService:
    """负责主图版本、项目权限和房间确认的事务边界。"""

    def __init__(self, cad: CadService):
        """复用 CAD 原件校验、预览缓存及请求级数据库会话。"""
        self.cad = cad
        self.workspace = cad.workspace
        self.repo = self.workspace.repo

    async def _main(self, project_id: UUID, file_id: UUID) -> bool:
        """在判定主图状态前校验文件归属，避免通过返回信息泄漏其他项目。"""
        _, file = await self.workspace.resolve_file(project_id, file_id)
        if file.category != "main_dwg" or not file.original_name.lower().endswith(".dwg"):
            raise InvalidMaterial("ROOM_MAIN", "Room analysis requires a main DWG.")
        return await self.repo.current_main(project_id) == file_id

    async def catalog(self, project_id: UUID, file_id: UUID) -> RoomCatalog:
        """读取文件版本下的轻量目录，历史主图也可以独立查阅。"""
        current = await self._main(project_id, file_id)
        groups = await self.repo.room_groups(project_id, file_id)
        return RoomCatalog(
            current=current,
            groups=[GroupView.model_validate(group, from_attributes=True) for group in groups],
            rooms=await self.repo.room_summaries(project_id, file_id),
        )

    async def _room(self, project_id: UUID, file_id: UUID, room_id: UUID) -> ProjectRoom:
        """按完整归属链读取房间，跨主图的房间编号也视为不存在。"""
        row = await self.repo.room(project_id, file_id, room_id)
        if not row:
            raise NotFound("ROOM_NOT_FOUND", "Room not found.")
        return row

    async def read(self, project_id: UUID, file_id: UUID, room_id: UUID) -> RoomDetail:
        """仅在查看或编辑指定房间时读取完整证据。"""
        await self._main(project_id, file_id)
        return detail(await self._room(project_id, file_id, room_id))

    async def _lock(self, project_id: UUID, file_id: UUID):
        """上传、房间与分组写入共用项目锁，保证权限和重叠检测与最终提交一致。"""
        project, _ = await self.workspace.projects.require_access(project_id, write=True)
        self.workspace.ensure_open(project)
        if not await self._main(project_id, file_id):
            raise Conflict("ROOM_STALE", "A newer main drawing exists.")
        project.last_activity_at = datetime.now(UTC)
        return {group.id: group for group in await self.repo.room_groups(project_id, file_id)}

    async def save_group(self, project_id: UUID, file_id: UUID, data: GroupInput, group_id: UUID | None = None) -> GroupView:
        """新增或改名一个分组，禁止重名及改名时静默引入跨组重叠。"""
        groups = await self._lock(project_id, file_id)
        target = (data.floor, data.zone, data.scheme)
        if any(g.id != group_id and (g.floor, g.zone, g.scheme) == target for g in groups.values()):
            raise Conflict("SCOPE_EXISTS", "Drawing group already exists.")
        if group_id is None:
            group = DrawingScope(project_id=project_id, file_id=file_id, version=1, **data.model_dump())
            self.repo.add(group)
        else:
            group = require_group(groups, group_id)
            if not isinstance(data, GroupEdit) or group.version != data.expected_version:
                raise Conflict("SCOPE_CONFLICT", "Drawing group changed.")
            if (group.floor, group.scheme) != (data.floor, data.scheme):
                rows = await self.repo.room_summaries(project_id, file_id)
                others = [r for r in rows if r.group_id != group_id and same_plan(groups[r.group_id], data)]
                if others and await to_thread.run_sync(groups_overlap, [r for r in rows if r.group_id == group_id], others):
                    raise Conflict("SCOPE_OVERLAP", "Moving this group introduces overlapping rooms.")
            group.floor, group.zone, group.scheme = target
            group.version += 1
        await self.workspace.db.flush()
        result = GroupView.model_validate(group, from_attributes=True)
        await self.workspace.db.commit()
        return result

    async def delete_group(self, project_id: UUID, file_id: UUID, group_id: UUID, version: int) -> None:
        """只允许移除当前版本的空分组，不级联删除房间。"""
        groups = await self._lock(project_id, file_id)
        group = require_group(groups, group_id)
        if group.version != version:
            raise Conflict("SCOPE_CONFLICT", "Drawing group changed.")
        if any(r.group_id == group_id for r in await self.repo.room_summaries(project_id, file_id)):
            raise Conflict("SCOPE_IN_USE", "Drawing group is not empty.")
        await self.workspace.db.delete(group)
        await self.workspace.db.commit()

    async def delete_room(self, project_id: UUID, file_id: UUID, room_id: UUID, version: int) -> None:
        """按房间编号与版本删除指定结果，保留原件及其他房间。"""
        groups = await self._lock(project_id, file_id)
        row = await self._room(project_id, file_id, room_id)
        if row.version != version:
            raise Conflict("ROOM_CONFLICT", "Room version changed.")
        rows = await self.repo.room_summaries(project_id, file_id)
        clear_empty_basis(groups[row.scope_id], rows, room_id)
        await self.workspace.db.delete(row)
        await self.workspace.db.commit()

    async def recognize(self, project_id: UUID, file_id: UUID, scope: RoomScope | RoomPoint, shape: RoomShape | None = None) -> RoomResult:
        """点选、框选及校正共用最新主图检查，此处不保存候选或锁定项目。"""
        result, _ = await self._analyze(project_id, file_id, scope, shape)
        return result

    async def _analyze(
        self, project_id: UUID, file_id: UUID, scope: RoomScope | RoomPoint, shape: RoomShape | None = None
    ) -> tuple[RoomResult, CachedPreview]:
        """保留本次分析的同一份已校验预览，避免裁图时二次加载不同快照。"""
        if not await self._main(project_id, file_id):
            raise Conflict("ROOM_STALE", "A newer main drawing exists.")
        entry, _ = await self.cad.preview(project_id, file_id)
        result = await to_thread.run_sync(evaluate, self.cad.cache, entry, scope, shape)
        return result, entry

    async def _review_context(self, project_id: UUID, file_id: UUID, request: VisionRequest, scale: float) -> None:
        """核验当前主图所属分组及标定，不允许跨组读取缓存或按过期比例复核。"""
        # 发起外部推断沿用房间编辑权限，复核不写项目，不锁定其他编辑者。
        project, _ = await self.workspace.projects.require_access(project_id, write=True, lock=False)
        self.workspace.ensure_open(project)
        if not await self._main(project_id, file_id):
            raise Conflict("ROOM_STALE", "A newer main drawing exists.")
        groups = {g.id: g for g in await self.repo.room_groups(project_id, file_id)}
        if groups or request.group_id is not None:
            group = require_group(groups, request.group_id)
            if group.version != request.group_version:
                raise Conflict("SCOPE_CONFLICT", "Drawing group changed.")
            if group.basis and not isclose(group.basis["to_mm"][0], scale, rel_tol=1e-9):
                raise Conflict("SCOPE_SCALE", "Inconsistent drawing scale.")
        # 不在模型调用或等待并发结果期间占用数据库连接和事务。
        await self.workspace.db.rollback()

    async def review_vision(self, project_id: UUID, file_id: UUID, request: VisionRequest, reviews: VisionReviews) -> VisionReview:
        """单间和批量定位点都重新提取内环。复核仅返回建议，不更新房间与排除清单。"""
        # 先按主图访问权限复算，不能用客户端指定的任意图元路径裁图。
        result, entry = await self._analyze(project_id, file_id, request.scope)
        if not result.to_mm or not any(target.source == request.source for target in result.review_targets):
            raise InvalidMaterial("ROOM_REVIEW_TARGET", "Target is not an eligible inner ring.")
        scale = result.to_mm[0]
        await self._review_context(project_id, file_id, request, scale)
        review = await reviews.review(project_id, file_id, request, entry.drawing, scale)
        # 同一实例可能被不同点位、选区或排除清单引用。只复用视觉建议，试算永远按当前上下文重做。
        if review.finding and review.finding.category in {"coffee_table", "other_furniture"}:
            trial = await to_thread.run_sync(evaluate_trial, self.cad.cache, entry, request, result)
            review = review.model_copy(update={"trial": trial})
        # 推断中可能撤销项目权限、上传新图或更换分组基准，迟到建议也要重新校验。
        await self._review_context(project_id, file_id, request, scale)
        return review

    async def plans(self, project_id: UUID, file_id: UUID, request: PlanRequest) -> PlanResult:
        """只读检测已授权的当前主图，检测结果与用户尚未指定的分组无关。"""
        if not await self._main(project_id, file_id):
            raise Conflict("ROOM_STALE", "A newer main drawing exists.")
        entry, _ = await self.cad.preview(project_id, file_id)
        result = await to_thread.run_sync(evaluate_plans, self.cad.cache, entry, request)
        reviews = await self.repo.plan_reviews(project_id, file_id, [plan.key for plan in result.regions])
        for plan in result.regions:
            if row := reviews.get(plan.key):
                plan.version, plan.confirmed_title = row.version, row.title
        return result

    async def review_plan(self, project_id: UUID, file_id: UUID, request: PlanReviewInput) -> PlanRegion:
        """写入明确确认或撤回的图名，保留原图依据，不改动房间和楼层分组。"""
        project, _ = await self.workspace.projects.require_access(project_id, write=True, lock=False)
        self.workspace.ensure_open(project)
        # 分区位置和原图依据必须由服务端重新提取，不信任客户端提供的范围或原文。
        result = await self.plans(project_id, file_id, request)
        plan = next((item for item in result.regions if item.key == request.key), None)
        if plan is None:
            raise Conflict("PLAN_CONFLICT", "Drawing region changed.")
        # 与换图和房间确认共用事务锁，锁内重新校验版本，防止并发创建或撤回覆盖。
        await self._lock(project_id, file_id)
        row = (await self.repo.plan_reviews(project_id, file_id, [plan.key])).get(plan.key)
        if (row.version if row else 0) != request.expected_version or (not row and not request.title):
            raise Conflict("PLAN_CONFLICT", "Plan review changed.")
        if row is None:
            row = PlanReview(project_id=project_id, file_id=file_id, region_key=plan.key, version=0)
            self.repo.add(row)
        row.title = request.title
        row.version += 1
        row.evidence = plan.model_dump(mode="json", exclude={"confirmed_title", "version"})
        plan.confirmed_title, plan.version = row.title, row.version
        await self.workspace.db.commit()
        return plan

    async def recognize_batch(self, project_id: UUID, file_id: UUID, request: BatchRequest) -> BatchResult:
        """仅扫描有权访问的当前主图，既不创建默认分组，也不修改已确认快照。"""
        catalog = await self.catalog(project_id, file_id)
        if not catalog.current:
            raise Conflict("ROOM_STALE", "A newer main drawing exists.")
        existing = []
        expected_scale = None
        if catalog.groups or request.group_id is not None:
            groups = {g.id: g for g in catalog.groups}
            target = require_group(groups, request.group_id)
            expected_scale = target.basis.to_mm[0] if target.basis else None
            # 与保存时使用相同的楼层和方案判断，不能通过切换区域绕过重叠提示。
            existing = [room.shape for room in catalog.rooms if same_plan(groups[room.group_id], target)]
        entry, _ = await self.cad.preview(project_id, file_id)
        return await to_thread.run_sync(evaluate_batch, self.cad.cache, entry, request, existing, expected_scale)

    async def confirm(self, project_id: UUID, file_id: UUID, request: RoomConfirm, room_id: UUID | None = None) -> RoomChange:
        """按独立版本确认新增或编辑，重叠确认只能用于已看过的房间版本组合。"""
        project, _ = await self.workspace.projects.require_access(project_id, write=True, lock=False)
        self.workspace.ensure_open(project)
        result = await self.recognize(project_id, file_id, request.scope, request.shape)
        groups = await self._lock(project_id, file_id)
        row = await self._room(project_id, file_id, room_id) if room_id else None
        if (row.version if row else 0) != request.expected_version:
            raise Conflict("ROOM_CONFLICT", "Room version changed.")
        if not groups and request.group_id is None:
            group = DrawingScope(project_id=project_id, file_id=file_id, floor="未指定楼层", zone="默认区域", scheme="方案 A", version=1)
            self.repo.add(group)
            await self.workspace.db.flush()
            groups[group.id] = group
        else:
            group = require_group(groups, request.group_id)
            if group.version != request.group_version:
                raise Conflict("SCOPE_CONFLICT", "Drawing group changed.")
        rows = await self.repo.room_summaries(project_id, file_id)
        others = [r for r in rows if r.id != room_id and same_plan(groups[r.group_id], group)]
        # 同组多房间必须有一致比例。单房间可以重新标定，空组首次保存时建立坐标系。
        if group.basis and any(r.group_id == group.id for r in others):
            if not isclose(group.basis["to_mm"][0], result.to_mm[0], rel_tol=1e-9):
                raise Conflict("SCOPE_SCALE", "Inconsistent drawing scale.")
        else:
            group.basis = GroupBasis(
                unit=result.scope.unit, calibration=result.scope.calibration, to_mm=result.to_mm, to_source=result.to_source
            ).model_dump(mode="json")
        overlaps = await to_thread.run_sync(find_overlaps, result, others)
        if overlaps and request.acknowledged != {item.id: item.version for item in overlaps}:
            # 提示阶段不可产生新房间、分组或活动时间的变化。
            await self.workspace.db.rollback()
            return RoomChange(overlaps=overlaps)
        if row is None:
            row = ProjectRoom(project_id=project_id, file_id=file_id, version=0)
            self.repo.add(row)
        elif row.scope_id != group.id:
            clear_empty_basis(groups[row.scope_id], rows, room_id)
        row.scope_id = group.id
        row.version += 1
        row.snapshot = result.model_dump(mode="json")
        await self.workspace.db.flush()
        saved = detail(row)
        await self.workspace.db.commit()
        return RoomChange(saved=saved)
