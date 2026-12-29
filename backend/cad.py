"""Prepare local CAD working copies."""
import os
import platform
import shutil
import tempfile
import uuid
from pathlib import Path

from backend.shared.drawing import Dimension, DrawingPlan, Wall

__all__ = ["Dimension", "DrawingPlan", "Wall", "default_submit", "prepare", "queue_directory"]


def default_submit(output: Path | None = None) -> bool:
    """Choose the local CAD executor. A custom directory requests offline export."""
    if output is not None:
        return False
    system = platform.system()
    if system == "Windows":
        return True
    if system == "Darwin":
        return False
    raise ValueError(f"未支持自动选择平台 {system}，可用 --autolisp 导出到 CAD 工作站")


def queue_directory() -> Path:
    if platform.system() != "Windows":
        raise ValueError("C# 插件队列仅支持 Windows，请使用 --autolisp")
    local = os.getenv("LOCALAPPDATA")
    if not local or not Path(local).is_absolute():
        raise ValueError("无法确定 Windows 队列目录，请检查 LOCALAPPDATA")
    return Path(local) / "DrawPivot" / "jobs"


def prepare(source: Path, plan: DrawingPlan, *, output: Path | None = None,
            submit: bool | None = None, job_id: uuid.UUID | None = None) -> Path:
    """Publish the complete working directory atomically, including its ready marker."""
    if submit is None:
        submit = default_submit(output)
    if submit and output is not None:
        raise ValueError("自动提交使用固定的本机队列目录")
    encoded = plan.encode()
    with source.open("rb") as stream:
        header = stream.read(6)
    if source.suffix.lower() != ".dwg" or not (
        header.startswith(b"AC10") and len(header) == 6 and header[4:].isdigit()
    ):
        raise ValueError("需要带有效版本头的 DWG 文件，完整性由 CAD 检查")
    root = queue_directory() if submit else (output or Path("jobs"))
    job = root.resolve() / f"dp-{(job_id or uuid.uuid4()).hex}"
    job.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=job.parent) as temp:
        stage = Path(temp) / job.name
        stage.mkdir()
        drawing = stage / f"{job.name}.dwg"
        shutil.copyfile(source, drawing)
        drawing.with_suffix(".dpp").write_text(encoded, encoding="ascii", newline="\n")
        if submit:
            (stage / "ready").touch(exist_ok=False)
        stage.rename(job)
    return job / drawing.name
