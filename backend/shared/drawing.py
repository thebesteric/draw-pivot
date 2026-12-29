"""Portable drafting plan shared by the AutoLISP and .NET executors."""

import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Coordinate = Annotated[float, Field(ge=-1e9, le=1e9, strict=True)]
Point = tuple[Coordinate, Coordinate]


class Segment(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start: Point
    end: Point

    @model_validator(mode="after")
    def check_length(self):
        if math.dist(self.start, self.end) < 0.01:
            raise ValueError("线段长度必须至少为 0.01 mm")
        return self

    def normal(self) -> Point:
        length = math.dist(self.start, self.end)
        x, y = self.start
        return (y - self.end[1]) / length, (self.end[0] - x) / length


class Wall(Segment):
    kind: Literal["wall"]
    thickness: float = Field(ge=0.01, le=10000, strict=True)

    def points(self) -> list[Point]:
        nx, ny = self.normal()
        d = self.thickness / 2
        return [
            (x + side * d * nx, y + side * d * ny)
            for side, (x, y) in (
                (1, self.start),
                (1, self.end),
                (-1, self.end),
                (-1, self.start),
            )
        ]


class Dimension(Segment):
    kind: Literal["dimension"]
    offset: float = Field(ge=-1e6, le=1e6, strict=True)

    @model_validator(mode="after")
    def check_offset(self):
        if abs(self.offset) < 0.01:
            raise ValueError("标注偏移绝对值必须至少为 0.01 mm")
        return self

    def points(self) -> list[Point]:
        nx, ny = self.normal()
        x, y = self.start
        u, v = self.end
        return [
            self.start,
            self.end,
            ((x + u) / 2 + nx * self.offset, (y + v) / 2 + ny * self.offset),
        ]


Operation = Annotated[Wall | Dimension, Field(discriminator="kind")]


class DrawingPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    units: Literal["mm"]
    operations: list[Operation] = Field(min_length=1, max_length=5000)

    def encode(self) -> str:
        # ASCII data only. Both executors reject scripts and unknown operations.
        lines = [f"DP1 {len(self.operations)}"]
        for op in self.operations:
            tag = "W" if isinstance(op, Wall) else "D"
            coords = [value for point in op.points() for value in point]
            if any(abs(value) > 1e9 for value in coords):
                raise ValueError("生成坐标超出范围")
            lines.append(tag + " " + " ".join(f"{value:.6f}" for value in coords))
        return "\n".join(lines) + "\n"
