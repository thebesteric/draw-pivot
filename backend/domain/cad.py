from typing import Literal

from pydantic import BaseModel


class Bounds(BaseModel):
    min: tuple[float, float]
    max: tuple[float, float]


class Issue(BaseModel):
    code: str
    message: str
    blocks: list[str]


class InspectionReport(BaseModel):
    schema_version: Literal[1] = 1
    source_id: str
    adapter: str
    dwg_version: str | None
    source_unit: str | None
    bounds_source: Bounds | None
    layers: list[str] | None
    layouts: list[str] | None
    entity_counts: dict[str, int] | None
    dependencies: list[str] | None
    unsupported_objects: list[str] | None
    issues: list[Issue]
