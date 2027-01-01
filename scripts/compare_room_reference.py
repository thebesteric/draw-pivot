"""对指定版本的包厢平面执行只读对照，人工描边独立于自动构面，禁止用作通用识别规则。"""

import argparse
import hashlib
import json
from dataclasses import asdict
from itertools import pairwise
from math import ceil, dist
from pathlib import Path

import numpy as np
from shapely import Polygon, points

from backend.adapters.cad.reader import DwgReader
from backend.adapters.cad.room import RoomIndex
from backend.core.config import get_settings
from backend.domain.cad import Bounds
from backend.domain.room import Opening, Point, RoomPoint, RoomResult, RoomScope, RoomShape
from backend.domain.room_recognition import analyze
from backend.domain.room_search import search_room
from backend.schemas.cad import CadPreview
from backend.services.errors import ServiceError
from backend.tests.fixtures.room_references import ReferenceOpening, ReferenceRoom
from scripts.verify_room_accuracy import measure

# 源图为毫米制，局部原点取小包厢左内墙与下方窗线延长线的交点。两间共用同一个原点。
ORIGIN = (377584.046, 15518.175)
NAME_SOURCES = {"large": "4E4E", "small": "4E4F"}


def source(x: float, y: float) -> Point:
    """把人工量取的局部尺寸转换为原图坐标，不以自动识别结果做平移或配准。"""
    return ORIGIN[0] + x, ORIGIN[1] + y


LARGE = ReferenceRoom(
    "large",
    "修正平面方案",
    "mm",
    1,
    "大包厢",
    46_216_000,
    tuple(
        source(x, y)
        for x, y in [
            (4950, 0),
            (12550, 0),
            (12550, 400),
            (12870, 400),
            (12870, 5980),
            (12330, 5980),
            (12330, 6420),
            (10710, 6420),
            (10710, 6580),
            (8010, 6580),
            (8010, 6420),
            (5710, 6420),
            (5710, 240),
            (4950, 240),
        ]
    ),
    (ReferenceOpening("door", source(8560, 6580), source(10160, 6580), 6),),
    ((385495.718300355, 18643.34980927325), (388000, 19000)),
    ((382400, 15400), (390600, 22300)),
)
SMALL = ReferenceRoom(
    "small",
    "修正平面方案",
    "mm",
    1,
    "小包厢",
    33_534_925.28,
    tuple(
        source(x, y)
        for x, y in [
            (400, 0),
            (4050, 0),
            (4050, 240),
            (3478.603, 240),
            (3478.603, 400),
            (5550, 400),
            (5550, 5980),
            (3830, 5980),
            (3830, 6320),
            (0, 6320),
            (0, 400),
            (1055.320, 400),
            (1055.320, 240),
            (400, 240),
        ]
    ),
    (ReferenceOpening("door", source(2045, 6320), source(3445, 6320), 6), ReferenceOpening("window", source(750, 0), source(3750, 0))),
    ((379159.7287442886, 18251.06010472243), (378300, 19500)),
    ((377100, 15100), (383250, 22000)),
)


def trace(room: ReferenceRoom) -> RoomShape:
    """按复核图上的门窗端点换算有向边比例，不能跨墙角或把幕墙当作普通窗洞。"""
    openings = []
    for item in room.openings:
        for i, (a, b) in enumerate(pairwise((*room.corners, room.corners[0]))):
            if a[1] == b[1] == item.a[1] == item.b[1]:
                u, v = sorted((p[0] - a[0]) / (b[0] - a[0]) for p in (item.a, item.b))
                if 0 <= u < v <= 1:
                    openings.append(Opening(kind=item.kind, edge=i, start=u, end=v))
                    break
        else:
            raise ValueError("Reference opening is outside the surveyed edge.")
    return RoomShape(name=room.name, boundary=list(room.corners), openings=openings)


def compare_room(room: ReferenceRoom, index: RoomIndex, digest: str) -> dict:
    """保留原始点选和框选的状态，用同一份未经删减的证据复算校正稿。"""
    lo, hi = room.frame
    scope = RoomScope(sha256=digest, unit="mm", selection=Bounds(min=lo, max=hi))
    evidence = index.collect(scope)
    corrected = analyze(scope, evidence, trace(room))
    if not all(corrected.edge_sources) or corrected.name_source != NAME_SOURCES[room.key] or not measure(room, "trace", corrected).passed:
        raise ValueError(f"Missing evidence for {room.key} trace.")
    result = {
        "trace_mm2": corrected.area_mm2,
        "name_source": corrected.name_source,
        "edge_sources": corrected.edge_sources,
        "opening_sources": corrected.opening_sources,
        "automatic": [],
    }

    def record(mode: str, candidate: RoomResult, conflict: str | None = None):
        """冲突必须留空并定位，只有真实返回边界的结果才参与误差计算。"""
        row = {"mode": mode, "area_mm2": candidate.area_mm2, "notices": candidate.notices}
        if conflict:
            ring = any(issue.code == "INNER_RING" and issue.sources == ["4E46"] for issue in candidate.issues)
            if candidate.shape.boundary or candidate.area_mm2 is not None or conflict not in candidate.notices or not ring:
                raise ValueError(f"Unexpected inner ring result in {mode}.")
        else:
            delta = measure(room, mode, candidate)
            if (
                not delta.passed
                or candidate.name_source != corrected.name_source
                or sorted(candidate.opening_sources) != sorted(corrected.opening_sources)
            ):
                raise ValueError(f"Room trace mismatch for {room.key}/{mode}.")
            row.update(asdict(delta), area_delta_mm2=candidate.area_mm2 - corrected.area_mm2)
        return row

    small = room.key == "small"
    for i, seed in enumerate(room.seeds, 1):
        request = RoomPoint(sha256=digest, unit="mm", point=seed)
        result["automatic"].append(record(f"point-{i}", search_room(request, index.collect), "POINT_CONFLICT" if small else None))
    result["automatic"].append(record("frame", analyze(scope, evidence), "BOUNDARY_CONFLICT" if small else None))
    if small:
        # 用户确认本版 4E46 为茶几。使用与界面相同的逐实例排除逻辑复测，原图校验仍保留冲突。
        excluded = ["4E46"]
        reviewed = scope.model_copy(update={"excluded_sources": excluded})
        frame = analyze(reviewed, evidence)
        result["control"] = record("exclude-4E46", frame)
        request = RoomPoint(sha256=digest, unit="mm", point=room.seeds[0], excluded_sources=excluded)
        point = search_room(request, index.collect)
        result["excluded_point"] = record("point-exclude-4E46", point)
        # 确认校正时重新取原图证据，校验来源和面积计算均能沿用排除状态。
        confirmed = analyze(point.scope, index.collect(point.scope), trace(room))
        if len(confirmed.excluded_walls) != 4 or confirmed.area_mm2 != corrected.area_mm2 or confirmed.opening_sources != corrected.opening_sources:
            raise ValueError("Exclusion was lost during confirmation.")
    return result


def paper_check(corners: tuple[Point, ...], tree) -> dict:
    """按每边不超过 25 mm 的步距查最近的 PDF 笔画，保留每条边的两个端点。"""
    from scripts.compare_cad_reference import LIMIT_PT, paper

    distances = []
    for a, b in pairwise((*corners, corners[0])):
        samples = np.linspace(paper(*a), paper(*b), ceil(dist(a, b) / 25) + 1)
        _, errors = tree.query_nearest(points(samples), return_distance=True, all_matches=False)
        if len(errors) != len(samples):
            raise ValueError("Missing PDF strokes.")
        distances.extend(errors)
    return {"samples": len(distances), "max_pt": float(max(distances)), "outside": int(sum(d > LIMIT_PT for d in distances))}


def coffee_table_review(room_area_mm2: float, footprint_mm2: float) -> dict:
    """记录本版小包厢的人工判定，茶几不扣面积，保留误扣结果用于回归对照。"""
    return {
        "classification": "coffee_table",
        "confirmed_by": "user",
        "area_mm2": footprint_mm2,
        "deduction_mm2": 0,
        "reviewed_room_area_mm2": room_area_mm2,
        "if_deducted_mm2": room_area_mm2 - footprint_mm2,
    }


def compare(preview: CadPreview, tree) -> dict:
    """核对茶几、房间净边和纸面位置，仅对摘要匹配的原图应用人工判定。"""
    from scripts.compare_cad_reference import DWG

    if preview.report.source_sha256 != DWG or preview.report.source_unit != "mm":
        raise ValueError("Unexpected drawing version or unit.")
    index = RoomIndex(preview)
    data = {}
    for room in (LARGE, SMALL):
        data[room.key] = compare_room(room, index, DWG)
        data[room.key]["pdf"] = paper_check(room.corners, tree)
    ring = [
        w
        for w in index.collect(RoomScope(sha256=DWG, unit="mm", selection=Bounds(min=SMALL.frame[0], max=SMALL.frame[1]))).walls
        if w.source == "4E46"
    ]
    corners = tuple(w.start for w in ring)
    if len(ring) != 4 or any(w.end != corners[(i + 1) % 4] for i, w in enumerate(ring)):
        raise ValueError("Incomplete ring.")
    obstacle = Polygon(corners)
    big, little = Polygon(LARGE.corners), Polygon(SMALL.corners)
    if not obstacle.is_valid or not little.contains(obstacle) or big.intersects(little):
        raise ValueError("Invalid room relationship.")
    data["separation_mm"] = big.distance(little)
    data["4E46"] = coffee_table_review(data["small"]["trace_mm2"], obstacle.area)
    data["4E46"]["pdf"] = paper_check(corners, tree)
    return data


def check_digest(path: Path, expected: str) -> None:
    """只允许对已配准版本复测，防止同名文件被替换后沿用旧坐标。"""
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("File does not match the calibrated reference.")


def main() -> int:
    """在原件之外解析并输出对照结果，不调用项目保存接口。"""
    parser = argparse.ArgumentParser(description="比对同版包厢原图、PDF 与人工复核轮廓")
    parser.add_argument("dwg", type=Path)
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()
    try:
        return run(args.dwg, args.pdf)
    except ServiceError as error:
        parser.error(f"原图解析失败，请检查转换器和解析配置（{error.code}）。")
    except OSError:
        parser.error("请检查原图、完整 PDF 和本机转换器的路径。")
    except ValueError:
        parser.error("对照未通过，请检查原件版本、单位、房间轮廓或门窗证据。")


def run(dwg: Path, pdf: Path) -> int:
    """检查文件指纹后才进入本地解析，在导出指标前复核原件没有变化。"""
    import pymupdf

    from scripts.compare_cad_reference import DWG, PDF, reference

    for path, digest in ((dwg, DWG), (pdf, PDF)):
        check_digest(path, digest)
    preview = DwgReader(get_settings()).read(dwg, "room-comparison", DWG)
    with pymupdf.open(pdf) as document:
        report = compare(preview, reference(document[0])[0])
    for path, digest in ((dwg, DWG), (pdf, PDF)):
        check_digest(path, digest)
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(any(report[key]["pdf"]["outside"] for key in ("large", "small", "4E46")))


if __name__ == "__main__":
    raise SystemExit(main())
