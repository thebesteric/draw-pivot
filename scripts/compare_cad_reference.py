"""对照指定版本的 CAD 导出 PDF，离线核验预览几何与字形。仅用于配准过的验收样本。"""

import argparse
import hashlib
import itertools
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
import pymupdf
from shapely import LineString, Polygon, STRtree, contains_xy, distance, get_coordinates, linestrings, make_valid, points, union_all

DWG = "4c5eb17280618482815bfb4afef5163816cf303c70b3b2b3f3a2596538b0884f"
PDF = "28e109f00caf26fb22c6a0492411d194158c56524712e53c685f5bf4a209f556"
LIMIT_PT = 0.03
NUMBER = re.compile(r"[MLCQ]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def paper(x, y):
    """沿用图框 C3B3 和 F9A0 全局配准，禁止对局部对象重新拟合。"""
    return 2.26 + (x - 360170.822764) * 0.004781555797, 125.24 + (40439.474068 - y) * 0.004781600833


def bezier(control, steps):
    """均匀取参数样点，保留两端，支持直线、二次和三次贝塞尔。"""
    degree = len(control) - 1
    for k in range(steps + 1):
        t = k / steps
        weights = [math.comb(degree, i) * t**i * (1 - t) ** (degree - i) for i in range(degree + 1)]
        yield tuple(sum(v * w for v, w in zip(axis, weights, strict=True)) for axis in zip(*control, strict=True))


def sample(path, steps=8):
    """只读项目渲染器的绝对坐标路径，分离移动指令，避免跨子路径补线。"""
    tokens = NUMBER.findall(path)
    i, cmd, last = 0, "M", None
    while i < len(tokens):
        if tokens[i] in ("M", "L", "Q", "C"):
            cmd = tokens[i]
            i += 1
        size = {"M": 2, "L": 2, "C": 6, "Q": 4}[cmd]
        values = list(map(float, tokens[i : i + size]))
        control = list(zip(values[::2], values[1::2], strict=True))
        i += size
        if cmd != "M":
            yield from bezier([last, *control], steps)
        else:
            cmd = "L"
        last = control[-1]


def reference(page):
    """将 PDF 原生笔画转成空间索引，填色路径单独保存用于遮罩、文字和填充对照。"""
    strokes, fills, segments, regions = [], [], [], []
    for item in page.get_drawings():
        if item["fill"] is not None:
            fills.append((*item["rect"], *item["fill"][:3]))
            regions.append(item)
        if item["type"] != "s":
            continue
        for segment in item["items"]:
            match segment:
                case ("l", a, b):
                    strokes.append((tuple(a), tuple(b)))
                    segments.append(strokes[-1])
                case ("c", a, b, c, d):
                    curve = list(bezier([a, b, c, d], 32))
                    strokes.extend(itertools.pairwise(curve))
                case ("qu", quad):
                    q = [tuple(pt) for pt in (quad.ul, quad.ur, quad.lr, quad.ll, quad.ul)]
                    strokes.extend(itertools.pairwise(q))
    return STRtree(linestrings(strokes)), np.asarray(fills), STRtree(linestrings(segments)), regions


def chord_error(tree, path, point):
    """筛查最大偏差点附近的 PDF 原始直线，返回最贴合同一条曲线的两端最大距离。"""
    near = tree.query(points(point), predicate="dwithin", distance=0.11)
    coords = get_coordinates(tree.geometries[near]).reshape(-1, 2, 2)
    vector = coords[:, 1] - coords[:, 0]
    along = ((point - coords[:, 0]) * vector).sum(axis=1)
    # 只考虑垂足在线段内部的候选，排除端点附近擦过的其他笔画。
    valid = (along > 0) & (along < (vector * vector).sum(axis=1))
    if not valid.any():
        return None
    curve = LineString([paper(*p) for p in sample(path, 64)])
    return float(distance(curve, points(coords[valid])).max(axis=1).min())


def compare_paths(tree, group, details=False, segments=None):
    """逐个对象取最差样点到最近 PDF 笔画的距离，仅报告单向几何覆盖。"""
    coords, starts = [], []
    for _, path in group:
        starts.append(len(coords))
        coords.extend(paper(x, y) for x, y in sample(path, 4 if path.count("M") > 1 else 8))
    indices, distances = tree.query_nearest(points(coords), all_matches=False, return_distance=True)
    if not np.array_equal(indices[0], np.arange(len(coords))):
        raise ValueError("Incomplete PDF stroke query.")
    worst = np.maximum.reduceat(distances, starts)
    result = {
        "total": len(group),
        "within": int((worst <= LIMIT_PT).sum()),
        "median_pt": round(float(np.median(worst)), 5),
        "p95_pt": round(float(np.percentile(worst, 95)), 5),
        "largest": [[group[i][0], round(float(worst[i]), 4)] for i in worst.argsort()[:-4:-1]],
    }
    if details or segments is not None:
        # 指明偏差最大的纸面位置，便于逐一核对打印分段、邻近笔画和遮挡关系。
        stops = [*starts[1:], len(coords)]
        review = []
        chords = 0
        for i in np.flatnonzero(worst > LIMIT_PT):
            index = starts[i] + int(distances[starts[i] : stops[i]].argmax())
            x, y = coords[index]
            row = {"id": group[i][0], "delta_pt": float(worst[i]), "point_pt": [round(x, 4), round(y, 4)]}
            if segments is not None:
                error = chord_error(segments, group[i][1], np.asarray([x, y]))
                row["chord_endpoint_error_pt"] = error
                chords += int(error is not None and error <= 0.015)
            review.append(row)
        if details:
            result["review"] = review
        if segments is not None:
            result["chord_candidates"] = chords
    return result


def paper_region(path):
    """按预览的奇偶填充规则组合边界和孤岛，保留孔洞。"""
    region = Polygon()
    for loop in path.split("M")[1:]:
        polygon = Polygon([paper(*p) for p in sample("M" + loop, 24)])
        region = region.symmetric_difference(make_valid(polygon))
    return region


def region_matches(source, fills, regions, color=None):
    """按纸面容差双向检查遮罩和多环填充，区域内其他填色可能影响结论。"""
    a, b, c, d = source.bounds
    chosen = (fills[:, 0] >= a - LIMIT_PT) & (fills[:, 1] >= b - LIMIT_PT) & (fills[:, 2] <= c + LIMIT_PT) & (fills[:, 3] <= d + LIMIT_PT)
    if color is not None:
        chosen &= np.all(abs(fills[:, 4:] - color) <= 0.5 / 255, axis=1)
    pieces = []
    for i in np.flatnonzero(chosen):
        edges = regions[i]["items"]
        if len(edges) >= 3 and all(edge[0] == "l" for edge in edges):
            pieces.append(make_valid(Polygon([tuple(edge[1]) for edge in edges] + [tuple(edges[-1][-1])])))
    target = union_all(pieces)
    return source.difference(target.buffer(LIMIT_PT)).area < 1e-9 and target.difference(source.buffer(LIMIT_PT)).area < 1e-9


def adjacent_regions(solids, flagged, fills, regions):
    """复查相邻同色填充的整体覆盖，保留原先无法独立区分的对象记录。"""
    results = []
    for color, pieces in solids.items():
        pending = set(pieces).intersection(flagged)
        if not pending:
            continue
        # 按容差范围相连的轮廓分组，比较时仍使用未扩张的原图轮廓。
        merged = union_all(list(pieces.values()))
        neighborhoods = merged.buffer(LIMIT_PT)
        for area in getattr(neighborhoods, "geoms", [neighborhoods]):
            keys = sorted(key for key in pending if area.intersects(pieces[key]))
            if keys:
                rgb = np.asarray(list(bytes.fromhex(color[1:]))) / 255
                ok = region_matches(merged.intersection(area), fills, regions, rgb)
                results.append({"color": color, "ids": keys, "matched": ok})
    return results


def green_trend(path, gradient, palette):
    """本样图只含由暗绿到亮绿的渐变，按图形内色块中心沿渐变轴的亮度趋势分类。"""
    centers = (palette[:, :2] + palette[:, 2:4]) / 2
    inside = contains_xy(paper_region(path), centers[:, 0], centers[:, 1])
    green = palette[inside, 5]
    if len(np.unique(green)) < 2:
        return "single"
    start = np.array(paper(*gradient["start"]))
    axis = np.array(paper(*gradient["end"])) - start
    position = (centers[inside] - start) @ axis
    return "increasing" if np.dot(position - position.mean(), green - green.mean()) > 0 else "uncertain"


def glyph_box(entity, data):
    """将字形轮廓依次应用前进距离、字宽、字高、旋转与插入点变换。"""
    style = data["styles"][entity["style_id"]]["font"]
    scale = entity["height"]
    angle = math.radians(entity["angle"])
    cos, sin = math.cos(angle), math.sin(angle)
    x0, y0 = entity["bounds"]["min"]
    coords = []
    for glyph, dx, dy in data["runs"][entity["id"]]:
        for x, y in sample(data["glyphs"][glyph]["path"], 16):
            u, v = (x + dx) * scale * style["width"], (y + dy) * scale
            coords.append(paper(x0 + u * cos - v * sin, y0 + u * sin + v * cos))
    return np.array([*np.min(coords, axis=0), *np.max(coords, axis=0)])


def text_samples(data, fills, visible):
    """在预先选定的纸面窗口内按颜色合并文字墨迹框，避免把相邻墙线计入字形。"""
    result = {}
    for entity in visible:
        key = entity["id"]
        if key not in ("4E4E", "4E4F", "12453", "12329/6"):
            continue
        x, y = paper(*entity["bounds"]["min"])
        if key == "12329/6":
            left, top, right, bottom = x - 1, y - 2.5, x + 1, y + 2.5
        else:
            left, top, right, bottom = x - 0.1, y - 2, x + 5, y + 0.5
        color = [1, 1, 0] if key in ("4E4E", "4E4F") else [0, 0, 0]
        picked = fills[
            (fills[:, 0] >= left)
            & (fills[:, 1] >= top)
            & (fills[:, 2] <= right)
            & (fills[:, 3] <= bottom)
            & np.all(np.isclose(fills[:, 4:], color, atol=0.01), axis=1)
        ]
        if not len(picked) or key not in data["runs"]:
            result[key] = None
            continue
        expected = np.array([*picked[:, :2].min(axis=0), *picked[:, 2:4].max(axis=0)])
        actual = glyph_box(entity, data)
        result[key] = {
            "pdf": expected.round(4).tolist(),
            "preview": actual.round(4).tolist(),
            "max_delta_pt": round(float(abs(expected - actual).max()), 5),
        }
    return result


def compare(data, page, details=False):
    """按源图默认可见性分组，短线、曲线、图案分别计数，填色与遮罩核对包围盒。"""
    hidden = {layer["name"] for layer in data["layers"] if layer["off"] or layer["frozen"]}
    visible = [e for e in data["entities"] if not hidden.intersection(data["styles"][e["style_id"]]["layers"])]
    tree, fills, segments, regions = reference(page)
    center = (fills[:, :2] + fills[:, 2:4]) / 2
    paths = defaultdict(list)
    areas = defaultdict(list)
    trends = defaultdict(list)
    solids = defaultdict(dict)
    for e in visible:
        kind, key = e["kind"], e["id"]
        lo, hi = e["bounds"]["min"], e["bounds"]["max"]
        if kind == "LINE" and 0 < math.dist(lo, hi) < 300:
            paths["SHORT"].append((key, e["path"]))
        elif kind in ("ARC", "ELLIPSE", "SPLINE", "CIRCLE"):
            paths[kind].append((key, e["path"]))
        elif kind == "HATCH" and any(a == b for a, b in zip(lo, hi, strict=True)):
            areas["DEGENERATE"].append((key, False))
        elif key in data["patterns"] and data["patterns"][key]:
            paths["PATTERN"].append((key, data["patterns"][key]))
        elif kind in ("WIPEOUT", "HATCH"):
            x, bottom = paper(*lo)
            right, y = paper(*hi)
            if key in data["gradients"]:
                # 该版 PDF 用多级绿色色带近似渐变，检查范围内是否同时出现两端颜色。
                gradient = data["gradients"][key]
                inside = fills[
                    (center[:, 0] >= x - 0.01) & (center[:, 0] <= right + 0.01) & (center[:, 1] >= y - 0.01) & (center[:, 1] <= bottom + 0.01)
                ]
                colors = [np.array(list(bytes.fromhex(gradient[name][1:]))) / 255 for name in ("first", "last")]
                matched = all(np.any(np.all(abs(inside[:, 4:] - rgb) <= 0.01, axis=1)) for rgb in colors)
                areas["GRADIENT"].append((key, matched))
                # 打印机常把连续渐变切成离散色带。仅报告颜色范围内的多级取样，不等同于方向和颜色均正确。
                shades = inside[np.all((inside[:, 4:] >= np.minimum(*colors) - 0.01) & (inside[:, 4:] <= np.maximum(*colors) + 0.01), axis=1)]
                areas["GRADIENT_BANDS"].append((key, len(np.unique(shades[:, 4:].round(3), axis=0)) >= 2))
                trends[green_trend(e["path"], gradient, shades)].append(key)
            else:
                region = paper_region(e["path"])
                if kind == "WIPEOUT":
                    areas["WIPEOUT_INTERIOR"].append((key, region_matches(region, fills, regions, np.ones(3))))
                else:
                    solids[data["styles"][e["style_id"]]["color"]][key] = region
                    if e["path"].count("M") > 1:
                        areas["HATCH_INTERIOR"].append((key, region_matches(region, fills, regions)))
                candidates = fills[np.all(abs(fills[:, :4] - [x, y, right, bottom]) <= LIMIT_PT, axis=1)]
                if kind == "WIPEOUT":
                    candidates = candidates[np.all(candidates[:, 4:] > 0.99, axis=1)]
                direct = len(candidates) > 0
                areas[kind].append((key, direct))
                if not direct:
                    # 同一遮罩或孤岛填充可能分片打印，额外核对内部色块的联合外框。
                    pieces = fills[
                        (fills[:, 0] >= x - LIMIT_PT)
                        & (fills[:, 1] >= y - LIMIT_PT)
                        & (fills[:, 2] <= right + LIMIT_PT)
                        & (fills[:, 3] <= bottom + LIMIT_PT)
                    ]
                    if kind == "WIPEOUT":
                        pieces = pieces[np.all(pieces[:, 4:] > 0.99, axis=1)]
                    if len(pieces):
                        bounds = np.array([*pieces[:, :2].min(axis=0), *pieces[:, 2:4].max(axis=0)])
                        direct = bool(np.all(abs(bounds - [x, y, right, bottom]) <= LIMIT_PT))
                areas[kind + "_COMBINED"].append((key, direct))
    flagged = {key for key, ok in areas["HATCH_INTERIOR"] if not ok}
    return {
        "adjacent_regions": adjacent_regions(solids, flagged, fills, regions),
        "paths": {
            name: compare_paths(tree, group, details, segments if name in ("ARC", "CIRCLE", "ELLIPSE") else None) for name, group in paths.items()
        },
        "green_trends": {name: {"count": len(keys), "ids": keys if details else keys[:4]} for name, keys in trends.items()},
        "areas": {
            name: {
                "total": len(group),
                "matched": sum(bool(ok) for _, ok in group),
                "review": [key for key, ok in group if not ok][: None if details else 4],
            }
            for name, group in areas.items()
        },
        "text": text_samples(data, fills, visible),
        "vertical": sum(bool((data["styles"][e["style_id"]]["font"] or {}).get("vertical")) for e in visible if e["text"]),
        "rotated": sum(abs(abs(e["angle"]) - 90) < 0.001 for e in visible if e["text"]),
    }


def main():
    """仅接受指定版本的预览与参考 PDF，打印数值记录，绝不改写原件。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path, help="Original DWG or CadPreview JSON")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--details", action="store_true", help="Include every flagged instance and worst stroke sample in PDF points")
    args = parser.parse_args()
    if args.source.suffix.lower() == ".dwg":
        from backend.adapters.cad.reader import DwgReader
        from backend.core.config import get_settings

        # 与生产环境共用只读副本和转换预算，离线检查仅使用系统预置字体目录。
        data = DwgReader(get_settings()).read(args.source, "compare", DWG).model_dump(mode="json")
    else:
        data = json.loads(args.source.read_text(encoding="utf8"))
    with args.pdf.open("rb") as stream:
        if data["report"]["source_sha256"] != DWG or hashlib.file_digest(stream, "sha256").hexdigest() != PDF:
            raise ValueError("The inputs do not match the calibrated reference pair.")
    with pymupdf.open(args.pdf) as pdf:
        print(json.dumps(compare(data, pdf[0], args.details), indent=2))


if __name__ == "__main__":
    main()
