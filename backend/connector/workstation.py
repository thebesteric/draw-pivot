import hashlib
import json
import logging
import os
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

import httpx
import psutil

from backend import cad
from backend.shared.protocol import MAX_DWG, Environment, Progress, Task

log = logging.getLogger(__name__)


def detect(windows: bool, jobs: Path) -> Environment:
    if windows:
        root = Path(os.getenv("ProgramW6432", "C:/Program Files")) / "Autodesk"
        products = [path.parent.name for path in root.glob("AutoCAD */acad.exe")]
        try:
            recent = time.time() - (jobs / "plugin.heartbeat").stat().st_mtime < 15
        except OSError:
            recent = False
    else:
        products = [
            p.name
            for p in Path("/Applications").glob("Autodesk/AutoCAD*")
            if p.is_dir() and " LT " not in p.name
        ]
        recent = None
    running = any(
        (proc.info["name"] or "").lower() in {"acad.exe", "autocad"}
        for proc in psutil.process_iter(["name"])
    )
    return Environment(
        system="Windows" if windows else "macOS",
        engine="C#" if windows else "AutoLISP",
        installations=products[:32],
        running=running,
        plugin_recent=recent,
    )


class Workstation:
    def __init__(self, home: Path):
        self.windows = cad.default_submit()
        self.jobs = cad.queue_directory() if self.windows else home / "jobs"
        self.home = home
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.database = home / "local.db"
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS tasks(
                id TEXT PRIMARY KEY, local TEXT UNIQUE, fingerprint TEXT, published INTEGER
            )""")

    def reserve(self, task: Task) -> tuple[uuid.UUID, bool]:
        # Never accept a local path or pick up a pre-existing user's drawing from a message.
        fingerprint = hashlib.sha256(
            (task.sha256 + task.plan.encode()).encode()
        ).hexdigest()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO tasks VALUES (?,?,?,0)",
                (task.id, uuid.uuid4().hex, fingerprint),
            )
            local, original, published = db.execute(
                "SELECT local,fingerprint,published FROM tasks WHERE id=?", (task.id,)
            ).fetchone()
            if original != fingerprint:
                raise ValueError("已接收的任务内容发生变化，已停止执行")
            return uuid.UUID(local), bool(published)

    def environment(self) -> Environment:
        return detect(self.windows, self.jobs)

    def stage(self, task: Task, client: httpx.Client) -> Path:
        local, published = self.reserve(task)
        folder = self.jobs / f"dp-{local.hex}"
        drawing = folder / f"{folder.name}.dwg"
        if not folder.exists():
            if published:
                raise ValueError("工作副本已移除，请人工检查，未重复下发")
            source = self.home / f"{local.hex}.dwg"
            sha = hashlib.sha256()
            try:
                with client.stream("GET", f"/api/jobs/{task.id}/source") as r:
                    r.raise_for_status()
                    with source.open("wb") as file:
                        for chunk in r.iter_bytes(1024 * 1024):
                            if file.tell() + len(chunk) > MAX_DWG:
                                raise ValueError("DWG 超过大小限制")
                            sha.update(chunk)
                            file.write(chunk)
                if sha.hexdigest() != task.sha256:
                    raise ValueError("底图完整性校验失败")
                cad.prepare(
                    source,
                    task.plan,
                    job_id=local,
                    submit=self.windows,
                    output=None if self.windows else self.jobs,
                )
            finally:
                source.unlink(missing_ok=True)
        if folder.is_symlink() or folder.is_junction() or not drawing.is_file():
            raise ValueError("工作目录或图纸无效")
        if not self.windows:
            (folder / "connector.job").touch()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE tasks SET published=1 WHERE id=?", (task.id,))
        log.info("工作副本 %s", drawing)
        return drawing

    def check(self, task: Task, drawing: Path) -> tuple[Progress, Path | None]:
        folder = drawing.parent
        if self.windows:
            receipt = folder / "status.json"
            if not receipt.exists():
                running = (folder / "running").exists()
                return Progress(
                    id=task.id,
                    state="drawing" if running else "waiting_cad",
                    detail="CAD 已领取任务" if running else "等待 AutoCAD 执行 DPSTART",
                ), None
            status = json.loads(receipt.read_bytes())
            if not isinstance(status, dict) or status.get("ok") is not True:
                reason = status.get("error") if isinstance(status, dict) else ""
                raise ValueError(str(reason or "CAD 任务失败")[:360])
            result = folder / "result.dwg"
        else:
            decision = folder / "decision.txt"
            value = decision.read_text("ascii").strip() if decision.exists() else ""
            if value == "reject":
                raise ValueError("设计师放弃了本次工作副本")
            if value != "send":
                detail = (
                    f"打开 ~/.drawpivot/connector/jobs/{folder.name}/{drawing.name}，"
                    "DPDRAW 后复核、QSAVE，再执行 DPSEND。放弃请执行 DPREJECT"
                )
                return Progress(id=task.id, state="review", detail=detail), None
            result = drawing
        if (
            folder.is_symlink()
            or folder.is_junction()
            or result.is_symlink()
            or not result.is_file()
            or result.stat().st_size > MAX_DWG
        ):
            raise ValueError("CAD 输出缺失或文件不符合要求")
        return Progress(id=task.id, state="uploading"), result

    @staticmethod
    def upload(task: Task, result: Path, client: httpx.Client):
        with result.open("rb") as file:
            sha = hashlib.file_digest(file, "sha256").hexdigest()
            if sha == task.sha256:
                raise ValueError("工作副本没有变化，请确认已绘制并保存")
            file.seek(0)
            response = client.post(
                f"/api/jobs/{task.id}/result",
                data={"sha256": sha},
                files={"result": ("result.dwg", file, "application/octet-stream")},
            )
            response.raise_for_status()
