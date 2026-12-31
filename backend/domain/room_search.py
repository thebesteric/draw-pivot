"""从室内点击点按实际距离逐步检索墙线，复用框选的构面与证据关联。"""

from collections.abc import Callable

from backend.domain.cad import Bounds
from backend.domain.room import RoomPoint, RoomResult, RoomScope
from backend.domain.room_recognition import Evidence, RoomError, analyze, scale_for

RADII_MM = (1500, 3000, 6000, 12000, 24000)


def search_room(request: RoomPoint, collect: Callable[[RoomScope], Evidence], reference_length: float | None = None) -> RoomResult:
    """使用同一主图索引逐级扩大正方形范围，只在缺少闭合面时继续搜索。"""
    scale = scale_for(request, Evidence(reference_length=reference_length))
    if not scale:
        raise RoomError("ROOM_UNIT")
    x, y = request.point
    for radius in RADII_MM:
        delta = radius / scale
        bounds = Bounds(min=(x - delta, y - delta), max=(x + delta, y + delta))
        scope = RoomScope(sha256=request.sha256, selection=bounds, seed=request.point, unit=request.unit, calibration=request.calibration)
        # 每轮重新查询完整证据，不能把前一轮的副本重复累加，也不能在拒绝小面后改选外框。
        result = analyze(scope, collect(scope))
        if "OPEN_BOUNDARY" not in result.notices:
            return result
    result.notices.remove("OPEN_BOUNDARY")
    result.notices.append("POINT_SEARCH_LIMIT" if result.walls else "POINT_NO_WALLS")
    return result
