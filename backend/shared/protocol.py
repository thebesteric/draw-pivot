from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .drawing import DrawingPlan

MAX_DWG = 128 * 1024 * 1024
Id = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Pairing(Message):
    code: str = Field(min_length=16, max_length=128)
    name: str = Field(min_length=1, max_length=64)


class Environment(Message):
    system: Literal["Windows", "macOS"]
    engine: Literal["C#", "AutoLISP"]
    installations: list[str] = Field(max_length=32)
    running: bool
    plugin_recent: bool | None


class Task(Message):
    id: Id
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    plan: DrawingPlan


class Progress(Message):
    id: Id
    state: Literal[
        "preparing", "waiting_cad", "drawing", "review", "uploading", "failed"
    ]
    detail: str = Field(default="", max_length=400)


class Heartbeat(Message):
    environment: Environment
    progress: Progress | None = None
