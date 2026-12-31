"""把复杂线型的文字定义转换为沿路径重复的标记。"""

import math
from collections.abc import Callable
from itertools import pairwise

from ezdxf.lldxf.tags import Tags
from ezdxf.path import Path

from backend.domain.cad import EntityStyle, FontStyle, LineLabel

from .inspector import ObjectDiagnostics


def read_labels(tags: Tags, font: Callable[[str], tuple[FontStyle, float]]) -> tuple[LineLabel, ...]:
    """按组码 49 划分元素，文字插入点在当前线段或间隔的末端。"""
    groups = []
    for tag in tags:
        if tag.code == 49:
            groups.append({})
        if groups:
            groups[-1].setdefault(tag.code, tag.value)
    phase = 0.0
    result = []
    for group in groups:
        phase += abs(group[49])
        flags = group.get(74, 0)
        if not flags:
            continue
        if flags & 4 or not flags & 2 or not group.get(9):
            raise ValueError("Unsupported linetype shape.")
        face, height = font(group.get(340, ""))
        label = LineLabel(
            text=group[9],
            phase=phase,
            offset=(group.get(44, 0), group.get(45, 0)),
            height=abs(group.get(46, 1)) * height,
            rotation=math.degrees(group.get(50, 0)),
            absolute=bool(flags & 1),
            font=face,
        )
        if not all(math.isfinite(v) for v in (label.phase, label.height, label.rotation, *label.offset)):
            raise ValueError("Invalid linetype dimensions.")
        result.append(label)
    if len(result) > 16:
        raise ValueError("Too many labels in a linetype cycle.")
    return tuple(result)


def scaled_labels(labels: tuple[LineLabel, ...], scale: float) -> tuple[LineLabel, ...]:
    """缩放线型的距离和字高，角度与宽度比例保持不变。"""
    if scale == 1:
        return labels
    return tuple(
        label.model_copy(
            update={
                "phase": label.phase * scale,
                "height": label.height * scale,
                "offset": tuple(v * scale for v in label.offset),
            }
        )
        for label in labels
    )


def place_labels(path: Path, style: EntityStyle, diagnostics: ObjectDiagnostics) -> list[tuple[int, float, float, float]]:
    """按累计弧长定位标记并沿切线旋转，保留原始曲线供 SVG 描边和拾取。"""
    period = sum(style.dashes)
    if not math.isfinite(period) or period <= 0 or path.has_sub_paths:
        diagnostics.approximate("COMPLEX_LINETYPE")
        return []
    marks = []
    positions = [label.phase for label in style.labels]
    start = 0.0
    for a, b in pairwise(path.approximate(segments=48)):
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy)
        if length == 0:
            continue
        end = start + length
        # 在分配位置数组之前估算重复次数，极小周期不能耗尽预览资源。
        if not math.isfinite(end) or end / period * len(positions) > diagnostics.summary.remaining_marks:
            diagnostics.approximate("LINE_LABEL_LIMIT")
            return []
        ux, uy = dx / length, dy / length
        for i, label in enumerate(style.labels):
            while positions[i] < end:
                if len(marks) >= diagnostics.summary.remaining_marks:
                    diagnostics.approximate("LINE_LABEL_LIMIT")
                    return []
                along = positions[i] - start + label.offset[0]
                normal = label.offset[1]
                x = a.x + ux * along - uy * normal
                y = a.y + uy * along + ux * normal
                angle = label.rotation + (0 if label.absolute else math.degrees(math.atan2(dy, dx)))
                if not all(map(math.isfinite, (x, y, angle))):
                    diagnostics.approximate("COMPLEX_LINETYPE")
                    return []
                marks.append((i, round(x, 8), round(y, 8), round(angle, 6)))
                positions[i] += period
        start = end
    diagnostics.summary.remaining_marks -= len(marks)
    return marks
