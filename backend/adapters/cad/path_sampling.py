"""对 CAD 预览中的绝对坐标路径采样，供局部裁图和图纸对照共用。"""

import math
import re

NUMBER = re.compile(r"[MLCQ]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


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
