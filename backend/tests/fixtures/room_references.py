"""标准房间设计基准。固定源图坐标、名义面积与比例，独立于样图生成器和识别结果。"""

from dataclasses import dataclass

from backend.domain.room import Point, Unit


@dataclass(frozen=True)
class ReferenceOpening:
    """设计洞口以两个源图端点定位，允许沿相反方向识别。"""

    kind: str
    a: Point
    b: Point
    source_count: int = 1


@dataclass(frozen=True)
class ReferenceRoom:
    """每个样本有两个室内测点、一个框选范围和独立的设计尺寸。"""

    key: str
    drawing: str
    unit: Unit | None
    mm_per_unit: float
    name: str
    area_mm2: float
    corners: tuple[Point, ...]
    openings: tuple[ReferenceOpening, ...]
    seeds: tuple[Point, Point]
    frame: tuple[Point, Point]


DINING = ((150, 150), (5850, 150), (5850, 4050), (150, 4050))
ENTRANCE = ReferenceOpening("door", (1200, 150), (2100, 150))
SHARED = ReferenceOpening("door", (5000, 1200), (5000, 2800), 6)

ROOMS = (
    ReferenceRoom("dining", "dining", "mm", 1, "餐厅 01", 22_230_000, DINING, (ENTRANCE,), ((3000, 2100), (2200, 1700)), ((0, 0), (6000, 4200))),
    # 同一套源坐标另设已知长度，直线 36 长 900 个源单位，标定为 1,800 mm。
    ReferenceRoom(
        "calibrated", "unitless", None, 2, "01 / DINING", 88_920_000, DINING, (ENTRANCE,), ((2300, 3400), (400, 300)), ((0, 0), (6000, 4200))
    ),
    ReferenceRoom(
        "meeting",
        "room_partition",
        "mm",
        1,
        "会议室",
        20_000_000,
        ((0, 0), (5000, 0), (5000, 4000), (0, 4000)),
        (SHARED, ReferenceOpening("window", (900, 4000), (2700, 4000), 2)),
        ((2000, 1500), (4800, 2000)),
        ((-100, -100), (5100, 4100)),
    ),
    ReferenceRoom(
        "office",
        "room_partition",
        "mm",
        1,
        "办公室",
        16_000_000,
        ((5000, 0), (9000, 0), (9000, 4000), (5000, 4000)),
        (SHARED, ReferenceOpening("window", (5700, 0), (6700, 0)), ReferenceOpening("window", (7300, 0), (8300, 0))),
        ((6300, 2000), (5200, 2000)),
        ((4900, -100), (9100, 4100)),
    ),
    ReferenceRoom(
        "living",
        "room_metric",
        "m",
        1000,
        "起居室",
        21_000_000,
        (
            (382.0001254, 18.0003754),
            (388.0001254, 18.0003754),
            (388.0001254, 20.5003754),
            (386.0001254, 20.5003754),
            (386.0001254, 22.0003754),
            (382.0001254, 22.0003754),
        ),
        (
            ReferenceOpening("door", (383.0001254, 18.0003754), (383.9001254, 18.0003754)),
            ReferenceOpening("window", (382.0001254, 18.8003754), (382.0001254, 20.3003754)),
        ),
        ((383, 20), (387, 19)),
        ((381.9, 17.9), (388.1, 22.1)),
    ),
    ReferenceRoom(
        "study",
        "room_metric",
        "m",
        1000,
        "书房",
        (5000.2504 + 4000) * 3500.1254 / 2,
        ((397.0001254, 18.0003754), (402.0003758, 18.0003754), (401.0001254, 21.5005008), (397.0001254, 21.5005008)),
        (),
        ((399, 20), (397.3, 18.3)),
        ((396.9, 17.9), (402.1, 21.6)),
    ),
)
