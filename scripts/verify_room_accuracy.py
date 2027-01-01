"""离线测量标准 DWG 的房间识别精度。通过 python -m scripts.verify_room_accuracy 运行。"""

import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from math import dist, isclose, isfinite
from pathlib import Path

from pydantic import ValidationError
from shapely import Polygon

from backend.adapters.cad.reader import DwgReader
from backend.adapters.cad.room import RoomIndex
from backend.core.config import Settings
from backend.domain.cad import Bounds
from backend.domain.room import Calibration, Point, RoomPoint, RoomResult, RoomScope
from backend.domain.room_recognition import RoomError, analyze
from backend.domain.room_search import search_room
from backend.services.errors import ServiceError
from backend.tests.fixtures.room_references import ROOMS, ReferenceRoom

FIXTURES = Path(__file__).resolve().parents[1] / "backend" / "tests" / "fixtures"
LENGTH_LIMIT_MM = 1.0
AREA_LIMIT_PERCENT = 0.1


@dataclass(frozen=True)
class Measurement:
    """保留每次识别的原始误差，不用平均值掩盖某一次失败。"""

    key: str
    mode: str
    boundary_mm: float
    area_percent: float
    width_mm: float | None
    endpoint_mm: float | None

    @property
    def passed(self) -> bool:
        """所有适用的指标都必须在容差内，判定前不舍入。"""
        lengths = (self.boundary_mm, self.width_mm, self.endpoint_mm)
        return self.area_percent <= AREA_LIMIT_PERCENT and all(v is None or v <= LENGTH_LIMIT_MM for v in lengths)


def boundary_error(expected: tuple[Point, ...], actual: list[Point]) -> float:
    """枚举起点与方向，取最大对应角点距离的最小值，禁止额外平移、缩放或旋转。"""
    polygon = Polygon(actual)
    if not polygon.is_valid or polygon.is_empty:
        raise ValueError("Invalid or missing room boundary.")
    # 仅去掉严格共线的冗余点。对应边上线性插值的距离不超过两端距离的最大值。
    corners = list(polygon.simplify(0).exterior.coords)[:-1]
    if len(corners) != len(expected):
        raise ValueError("Unexpected room corner count.")
    return min(
        max(dist(p, corners[(offset + sign * i) % len(corners)]) for i, p in enumerate(expected))
        for sign in (1, -1)
        for offset in range(len(corners))
    )


def opening_errors(reference: ReferenceRoom, result: RoomResult) -> tuple[float | None, float | None]:
    """在同类洞口中按端点距离一对一关联，同时检查数量、跨度、位置和图元来源。"""
    shape = result.shape
    if len(shape.openings) != len(reference.openings):
        raise ValueError("Unexpected opening count.")
    remaining = list(reference.openings)
    widths, endpoints = [], []
    for opening, sources in zip(shape.openings, result.opening_sources, strict=True):
        a = shape.boundary[opening.edge]
        b = shape.boundary[(opening.edge + 1) % len(shape.boundary)]
        p, q = [(a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])) for t in (opening.start, opening.end)]
        # 标准样图中同类洞口相距远大于容差，匹配后移除，不能重复命中同一扇窗。
        pairs = [
            (min(max(dist(p, o.a), dist(q, o.b)), max(dist(p, o.b), dist(q, o.a))), i) for i, o in enumerate(remaining) if o.kind == opening.kind
        ]
        if not pairs:
            raise ValueError("Unexpected opening kind.")
        error, index = min(pairs)
        item = remaining.pop(index)
        if len(set(sources)) != item.source_count:
            raise ValueError("Unexpected opening evidence.")
        widths.append(abs(dist(p, q) - dist(item.a, item.b)) * reference.mm_per_unit)
        endpoints.append(error * reference.mm_per_unit)
    return max(widths, default=None), max(endpoints, default=None)


def measure(reference: ReferenceRoom, mode: str, result: RoomResult) -> Measurement:
    """以独立名义比例把源图偏差换算成毫米，面积直接取服务端计算值。"""
    if not result.area_mm2 or not isfinite(result.area_mm2) or not result.to_mm:
        raise ValueError("Missing area or scale.")
    if not isclose(result.to_mm[0], reference.mm_per_unit, rel_tol=1e-12):
        raise ValueError("Incorrect unit conversion.")
    if result.shape.name != reference.name or not result.name_source:
        raise ValueError("Unexpected room label.")
    boundary = boundary_error(reference.corners, result.shape.boundary) * reference.mm_per_unit
    area = abs(result.area_mm2 - reference.area_mm2) / reference.area_mm2 * 100
    width, endpoint = opening_errors(reference, result)
    return Measurement(reference.key, mode, boundary, area, width, endpoint)


def recognize(reference: ReferenceRoom, index: RoomIndex, digest: str):
    """同一底图分别以两个不同室内点及一个独立框选范围进行识别。"""
    calibration = Calibration(entity_id="36", length_mm=1800) if reference.unit is None else None
    length = index.reference_length(calibration.entity_id) if calibration else None
    unit = "custom" if calibration else reference.unit
    for i, seed in enumerate(reference.seeds, 1):
        request = RoomPoint(sha256=digest, point=seed, unit=unit, calibration=calibration)
        yield f"point-{i}", search_room(request, index.collect, length)
    lo, hi = reference.frame
    scope = RoomScope(sha256=digest, selection=Bounds(min=lo, max=hi), unit=unit, calibration=calibration)
    yield "frame", analyze(scope, index.collect(scope))


def verify_rejections(drawing: str, index: RoomIndex, digest: str) -> dict[str, str]:
    """检查墙带、无依据的断口与内部闭环，缺少候选时也必须给出正确诊断。"""
    checks = {}
    if drawing == "unitless":
        try:
            search_room(RoomPoint(sha256=digest, point=(3000, 2100)), index.collect)
        except RoomError as error:
            if str(error) != "ROOM_UNIT":
                raise
            return {"missing-scale": "ROOM_UNIT"}
        raise ValueError("Uncalibrated room search was accepted.")
    unit = "m" if drawing == "room_metric" else "mm"
    cases = {
        "dining": [("wall", (150, 1200), "POINT_ON_WALL"), ("strip", (45, 1100), "POINT_TOO_SMALL")],
        "room_partition": [("threshold", (5000, 2000), "POINT_ON_WALL"), ("gap", (17000, 1800), "POINT_SEARCH_LIMIT")],
        "room_metric": [("ring", (415, 20), "POINT_CONFLICT")],
    }
    for key, point, notice in cases[drawing]:
        result = search_room(RoomPoint(sha256=digest, point=point, unit=unit), index.collect)
        if result.shape.boundary or result.area_mm2 is not None or notice not in result.notices:
            raise ValueError(f"Unexpected rejection for {key}.")
        checks[key] = notice
        if key in ("gap", "ring"):
            # 两种入口必须拒绝同一处问题，防止点选失败后框选误报面积。
            lo, hi, expected, code = (
                ((14900, -100), (20100, 4100), "OPEN_BOUNDARY", "GAP")
                if key == "gap"
                else ((411.9, 17.9), (418.1, 22.1), "BOUNDARY_CONFLICT", "INNER_RING")
            )
            scope = RoomScope(sha256=digest, unit=unit, selection=Bounds(min=lo, max=hi))
            frame = analyze(scope, index.collect(scope))
            if frame.shape.boundary or frame.area_mm2 is not None or expected not in frame.notices:
                raise ValueError(f"Unexpected frame rejection for {key}.")
            for value in (result, frame):
                if not any(issue.code == code and issue.sources for issue in value.issues):
                    raise ValueError(f"Missing diagnostic evidence for {key}.")
            checks[f"{key}-frame"] = expected
    return checks


def verify(settings: Settings) -> tuple[list[Measurement], dict[str, str]]:
    """读取真实 DWG，复用同一文件的索引，任何缺失的正样本都视为失败。"""
    reader = DwgReader(settings)
    rows = []
    rejections = {}
    for drawing in dict.fromkeys(r.drawing for r in ROOMS):
        path = FIXTURES / f"{drawing}.dwg"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        preview = reader.read(path, drawing, digest)
        index = RoomIndex(preview)
        for room in ROOMS:
            if room.drawing != drawing:
                continue
            if preview.report.source_unit != room.unit:
                raise ValueError(f"Unexpected source unit for {drawing}.")
            for mode, result in recognize(room, index, digest):
                try:
                    rows.append(measure(room, mode, result))
                except ValueError as exc:
                    raise ValueError(f"{room.key}/{mode}: {exc}") from exc
        rejections.update(verify_rejections(drawing, index, digest))
        if digest != preview.report.source_sha256 or digest != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"Source drawing changed: {drawing}.")
    return rows, rejections


def main() -> int:
    """默认输出逐例统计，机器可读模式保留完整精度，超限返回非零状态。"""
    parser = argparse.ArgumentParser(description="复测标准 DWG 房间边界、面积、门窗宽度与位置")
    parser.add_argument("--json", action="store_true", help="按 JSON 输出每一次识别结果")
    args = parser.parse_args()
    try:
        rows, rejections = verify(Settings())
    except ServiceError as error:
        parser.error(f"无法解析样图，请检查 LibreDWG 及解析配置（{error.code}）。")
    except ValidationError:
        parser.error("配置或房间数据格式异常，请核对配置及样图。")
    except OSError:
        parser.error("无法读取样图或执行转换器，请检查文件路径与访问权限。")
    except ValueError as error:
        parser.error(f"标准样图核验失败，请检查尺寸基准和诊断结果（{error}）。")
    if args.json:
        print(
            json.dumps(
                {
                    "length_limit_mm": LENGTH_LIMIT_MM,
                    "area_limit_percent": AREA_LIMIT_PERCENT,
                    "measurements": [{**asdict(row), "passed": row.passed} for row in rows],
                    "rejections": rejections,
                },
                allow_nan=False,
                indent=2,
            )
        )
    else:
        print("样本 / 入口    边界(mm)    面积(%)    洞宽(mm)    端点(mm)    结论")
        for row in rows:
            values = (row.boundary_mm, row.area_percent, row.width_mm, row.endpoint_mm)
            print(f"{row.key}/{row.mode}", *(f"{v:.9f}" if v is not None else "—" for v in values), "通过" if row.passed else "超限")
        print(f"精度通过 {sum(row.passed for row in rows)} / {len(rows)}，预期拒绝验证通过 {len(rejections)} 项")
    return int(not all(row.passed for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
