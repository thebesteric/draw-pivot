"""从确定性几何结果中提取可定位的复核对象，不执行模型调用或图元排除。"""

from itertools import pairwise

from shapely import LineString

from backend.domain.room import BoundaryIssue, ReviewTarget, Wall
from backend.domain.room_walls import WallTolerance


def review_targets(
    issues: list[BoundaryIssue], walls: list[Wall], column_sources: set[str], scale: float | None, tolerance: WallTolerance
) -> list[ReviewTarget]:
    """只接收由单个真实实例完整构成的内环，保留其他异常供人工校正。"""
    if not scale:
        return []
    targets = {}
    for issue in issues:
        if issue.code != "INNER_RING" or len(issue.sources) != 1:
            continue
        source = issue.sources[0]
        if source in targets or source in column_sources or not source or len(source) > 256 or any(c.isspace() for c in source):
            continue
        # 任意一个实例还可能包含分支、断口或多个轮廓，不能仅凭来源数量把它当成独立闭环。
        parts = [part for part in walls if part.source == source]
        if len(parts) < 3 or any(a.end != b.start for a, b in pairwise(parts)):
            continue
        line = LineString([parts[0].start, *(part.end for part in parts)])
        if not line.is_ring:
            continue
        # 内环来自构面后的网格，允许舍入尾差，排除只覆盖局部或跨区域的来源。
        bounds = issue.bounds
        if any(abs(a - b) > 2 * tolerance.grid for a, b in zip(line.bounds, (*bounds.min, *bounds.max), strict=True)):
            continue
        x, y, u, v = line.bounds
        targets[source] = ReviewTarget(source=source, bounds=bounds, size_mm=((u - x) * scale, (v - y) * scale))
    return list(targets.values())
