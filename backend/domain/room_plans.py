"""按墙线在源图中的连续范围发现平面，图名只用于人工核对。"""

from dataclasses import dataclass, field
from hashlib import sha256
from math import hypot
from typing import Literal
from unicodedata import normalize

from pydantic import BaseModel, Field

from backend.domain.cad import Bounds
from backend.domain.room import DrawingBasis, Point
from backend.domain.room_recognition import Evidence, RoomError, scale_for

# 分割留白应大于两侧扫描余量，确保平面之间互不侵入。
GUTTER_MM = 3200
PADDING_MM = 1500
MIN_SIDE_MM = 1500
MAX_PLANS = 64
MAX_SEGMENTS = 50000


class PlanRequest(DrawingBasis, extra="forbid"):
    """按整张主图和标定识别分区，不接受房间排除清单或分组推断。"""


class PlanTitle(BaseModel):
    """保留原图文字与插入点，方便核对图名依据。"""

    text: str = Field(description="原始平面图名文字")
    source: str = Field(description="原图文字的完整图元路径")
    position: Point = Field(description="原图文字插入点")


class PlanRegion(BaseModel):
    """独立墙线区域的定位信息，编号仅用于本次预览。"""

    key: str = Field(description="由本版原图墙线范围计算的分区标识，独立于列表顺序与图名")
    bounds: Bounds = Field(description="含边缘余量的源图扫描范围")
    title: str | None = Field(default=None, description="附近唯一可关联的平面图名，缺失或有歧义时为空")
    title_issue: Literal["MISSING", "AMBIGUOUS", "DUPLICATE"] | None = Field(
        default=None, description="图名缺失、归属模糊或同图重名，未发现疑点时为空"
    )
    sources: list[PlanTitle] = Field(default_factory=list, description="附近的原图图名线索，最多八处")
    version: int = Field(default=0, description="图名复核版本，零表示尚无确认记录")
    confirmed_title: str | None = Field(default=None, description="用户明确确认的图名，待核对或未确认时为空")
    label_count: int = Field(default=0, description="范围内不同位置的房名线索数，不能作为房间数")
    examples: list[str] = Field(default_factory=list, description="最多三个房名示例，供定位时核对")


class PlanResult(BaseModel):
    """按空间位置排列的分区预览，不创建项目分组。"""

    regions: list[PlanRegion] = Field(default_factory=list, description="独立平面建议范围，缺少有效墙线时为空")
    limited: bool = Field(default=False, description="受复杂度或无法展开的墙线影响，建议用框选复核")


@dataclass
class PlanEvidence:
    """从可见图层提取轻量投影，不复制门窗和房间构面证据。"""

    walls: list[tuple[Point, Point]] = field(default_factory=list)
    labels: list[tuple[str, Point]] = field(default_factory=list)
    titles: list[PlanTitle] = field(default_factory=list)
    limited: bool = False


def extent(lines: list[tuple[Point, Point]]) -> Bounds:
    """墙段已按两个坐标轴分别排序，直接求并集包围盒。"""
    return Bounds(min=tuple(min(a[i] for a, _ in lines) for i in (0, 1)), max=tuple(max(b[i] for _, b in lines) for i in (0, 1)))


def substantial(lines: list[tuple[Point, Point]], scale: float) -> bool:
    """排除孤线、狭长墙带，保留有缺口的三边房间和无名平面。"""
    if len(lines) < 3:
        return False
    bounds = extent(lines)
    return all((b - a) * scale >= MIN_SIDE_MM for a, b in zip(bounds.min, bounds.max))


def split(lines: list[tuple[Point, Point]], scale: float) -> tuple[list, list] | None:
    """寻找贯穿当前区域的最宽空带，整段投影参与计算，不能把长墙两端之间当成空白。"""
    best = 0
    parts = None
    for axis in (0, 1):
        ordered = sorted(lines, key=lambda line: line[0][axis])
        end = ordered[0][1][axis]
        cut = 0
        for index, (a, b) in enumerate(ordered):
            gap = (a[axis] - end) * scale
            if gap >= GUTTER_MM and gap > best:
                best, cut = gap, index
            end = max(end, b[axis])
        if cut:
            parts = ordered[:cut], ordered[cut:]
    return parts


def distance(point: Point, bounds: Bounds) -> float:
    """计算文字插入点到墙线外包框的最短距离。"""
    return hypot(*(max(0, lo - x, x - hi) for x, lo, hi in zip(point, bounds.min, bounds.max)))


def match_titles(boxes: list[Bounds], titles: list[PlanTitle], scale: float) -> list[tuple[list[PlanTitle], bool]]:
    """归属相近时将原文留给各相关平面复核，不按顺序硬分配。"""
    sources = [[] for _ in boxes]
    ambiguous = set()
    for title in titles:
        distances = [distance(title.position, b) * scale for b in boxes]
        nearest = min(distances)
        matches = [i for i, d in enumerate(distances) if d <= 10000 and d <= nearest + 1000]
        for index in matches:
            sources[index].append(title)
            if len(matches) > 1:
                ambiguous.add(index)
    return [(items, i in ambiguous or len({t.text for t in items}) > 1) for i, items in enumerate(sources)]


def detect_plans(request: PlanRequest, drawing: Bounds | None, data: PlanEvidence, reference_length: float | None = None) -> PlanResult:
    """先分离并排平面，再匹配附近图名，楼层和方案仍由使用者指定。"""
    scale = scale_for(request, Evidence(reference_length=reference_length))
    if not scale:
        raise RoomError("ROOM_UNIT")
    if not drawing:
        raise RoomError("ROOM_BOUNDARY")
    result = PlanResult(limited=data.limited)
    if not substantial(data.walls, scale):
        return result
    pending = [data.walls]
    boxes = []
    while pending:
        lines = pending.pop()
        parts = split(lines, scale)
        # 拆分后两侧都应有足够的墙体依据，避免把稀疏方案拆成多个构件。
        if parts and all(substantial(piece, scale) for piece in parts):
            if len(pending) + len(boxes) + 2 <= MAX_PLANS:
                pending.extend(parts)
                continue
            # 保留尚未细分的范围，达到上限也不丢弃余下区域。
            result.limited = True
        boxes.append(extent(lines))
    boxes.sort(key=lambda b: (-round(b.max[1] * scale), b.min[0]))
    margin = PADDING_MM / scale
    by_title = {}
    for region, (sources, uncertain) in zip(boxes, match_titles(boxes, data.titles, scale)):
        # 重名检测只作提醒，不能据此更改原文或合并物理区域。
        title = sources[0].text if sources and not uncertain else None
        key = sha256(region.model_dump_json().encode()).hexdigest()
        bounds = Bounds(
            min=tuple(max(x - margin, lo) for x, lo in zip(region.min, drawing.min)),
            max=tuple(min(x + margin, hi) for x, hi in zip(region.max, drawing.max)),
        )
        labels = {p: text for text, p in data.labels if distance(p, bounds) == 0}
        examples = list(dict.fromkeys(labels.values()))[:3]
        plan = PlanRegion(key=key, bounds=bounds, title=title, sources=sources[:8], label_count=len(labels), examples=examples)
        if not title:
            plan.title_issue = "AMBIGUOUS" if uncertain else "MISSING"
        else:
            normalized = "".join(normalize("NFKC", title).split()).casefold()
            previous = by_title.setdefault(normalized, plan)
            if previous is not plan:
                previous.title_issue = plan.title_issue = "DUPLICATE"
        result.regions.append(plan)
    return result
