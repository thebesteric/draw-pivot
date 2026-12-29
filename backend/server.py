"""Single-workspace Web service. SQLite persists device bindings and the CAD queue."""

import asyncio
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import (
    Depends,
    FastAPI,
    Form,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from backend.shared.drawing import DrawingPlan
from backend.shared.protocol import MAX_DWG, Heartbeat, Id, Pairing


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def bearer(connection) -> str:
    scheme, _, value = connection.headers.get("authorization", "").partition(" ")
    return value if scheme.lower() == "bearer" else ""


def store_dwg(upload, path: Path) -> str:
    sha = hashlib.sha256()
    size = 0
    with path.open("xb") as output:
        while chunk := upload.read(1024 * 1024):
            if not size and not (
                chunk.startswith(b"AC10") and len(chunk) >= 6 and chunk[4:6].isdigit()
            ):
                raise HTTPException(422, "DWG 文件头无效")
            size += len(chunk)
            if size > MAX_DWG:
                raise HTTPException(413, "单份 DWG 上限为 128 MiB")
            sha.update(chunk)
            output.write(chunk)
    if not size:
        raise HTTPException(422, "DWG 不能为空")
    return sha.hexdigest()


def create_app(root: Path, owner_key: str) -> FastAPI:
    if len(owner_key) < 24:
        raise ValueError("工作区密钥至少需要 24 个字符")
    root.mkdir(exist_ok=True, parents=True, mode=0o700)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def connect():
        db = sqlite3.connect(root / "workspace.db", isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    with closing(connect()) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS codes (hash TEXT PRIMARY KEY, expires REAL);
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY, name TEXT, hash TEXT UNIQUE, seen REAL, environment TEXT
            );
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, device TEXT, name TEXT, plan TEXT, sha256 TEXT,
                state TEXT, detail TEXT DEFAULT '', created REAL, result_hash TEXT
            );
            CREATE INDEX IF NOT EXISTS job_queue ON jobs(device, created);
        """)

    async def owner(request: Request):
        if not secrets.compare_digest(digest(bearer(request)), digest(owner_key)):
            raise HTTPException(401, "工作区密钥无效")

    def identity(connection):
        with closing(connect()) as db:
            return db.execute(
                "SELECT id FROM devices WHERE hash=?", (digest(bearer(connection)),)
            ).fetchone()

    async def device(request: Request):
        row = identity(request)
        if not row:
            raise HTTPException(401, "设备未绑定")
        return row["id"]

    web = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    @app.get("/")
    async def index():
        if not (web / "index.html").is_file():
            raise HTTPException(
                503,
                "请先执行 npm --prefix frontend run build 并重启服务，或使用 Vite 开发服务器",
            )
        return FileResponse(
            web / "index.html",
            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"},
        )

    @app.post("/api/codes", dependencies=[Depends(owner)])
    async def issue():
        code = secrets.token_urlsafe(18)
        with closing(connect()) as db:
            db.execute("DELETE FROM codes WHERE expires<=?", (time.time(),))
            db.execute(
                "INSERT INTO codes VALUES (?,?)", (digest(code), time.time() + 300)
            )
        return {"code": code}

    @app.post("/api/pair")
    async def pair(data: Pairing):
        token = secrets.token_urlsafe(32)
        key = uuid.uuid4().hex
        with closing(connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "DELETE FROM codes WHERE hash=? AND expires>?",
                (digest(data.code), time.time()),
            ).rowcount:
                raise HTTPException(403, "配对码无效或已过期")
            db.execute(
                "INSERT INTO devices(id,name,hash) VALUES (?,?,?)",
                (key, data.name, digest(token)),
            )
            db.commit()
        return {"id": key, "token": token}

    @app.delete("/api/devices/{key}", dependencies=[Depends(owner)])
    async def revoke(key: Id):
        with closing(connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM devices WHERE id=?", (key,))
            db.execute(
                """UPDATE jobs SET state='failed',detail='设备已解绑，本地任务可能仍在运行'
                          WHERE device=? AND state NOT IN ('completed','failed')""",
                (key,),
            )
            db.commit()
        return {"ok": True}

    @app.get("/api/dashboard", dependencies=[Depends(owner)])
    async def dashboard():
        with closing(connect()) as db:
            devices = db.execute("""SELECT id,name,environment,seen FROM devices
                                    ORDER BY rowid""").fetchall()
            jobs = db.execute("""SELECT id,device,name,state,detail,created FROM jobs
                                 ORDER BY created DESC LIMIT 100""").fetchall()
        return {
            "devices": [
                dict(
                    row,
                    environment=json.loads(row["environment"] or "null"),
                    online=(row["seen"] or 0) > time.time() - 15,
                )
                for row in devices
            ],
            "jobs": [dict(row) for row in jobs],
        }

    @app.post("/api/jobs", dependencies=[Depends(owner)])
    async def enqueue(
        source: UploadFile, target: Annotated[Id, Form()], plan: Annotated[str, Form()]
    ):
        try:
            drawing = DrawingPlan.model_validate_json(plan)
            drawing.encode()
        except ValueError:
            raise HTTPException(422, "计划应包含毫米制墙段或标注，请检查绘图 JSON")
        if not (source.filename or "").lower().endswith(".dwg"):
            raise HTTPException(422, "请选择 DWG")
        key = uuid.uuid4().hex
        folder = root / key
        folder.mkdir()
        try:
            sha = await asyncio.to_thread(store_dwg, source.file, folder / "source.dwg")
            with closing(connect()) as db:
                if not db.execute(
                    """INSERT INTO jobs(id,device,name,plan,sha256,state,created)
                    SELECT ?,id,?,?,?,'queued',? FROM devices WHERE id=?""",
                    (
                        key,
                        source.filename[:240],
                        drawing.model_dump_json(),
                        sha,
                        time.time(),
                        target,
                    ),
                ).rowcount:
                    raise HTTPException(404, "设备不存在")
        except Exception:
            shutil.rmtree(folder)
            raise
        return {"id": key}

    @app.get("/api/jobs/{key}/source")
    async def source_dwg(key: Id, target: str = Depends(device)):
        with closing(connect()) as db:
            if not db.execute(
                """SELECT id FROM jobs WHERE id=? AND device=?
                              AND state NOT IN ('failed','completed')""",
                (key, target),
            ).fetchone():
                raise HTTPException(404)
        return FileResponse(root / key / "source.dwg")

    @app.post("/api/jobs/{key}/result")
    async def receive_dwg(
        key: Id, result: UploadFile, sha256: str = Form(), target: str = Depends(device)
    ):
        with closing(connect()) as db:
            if not db.execute(
                "SELECT id FROM jobs WHERE id=? AND device=?", (key, target)
            ).fetchone():
                raise HTTPException(404)
        temp = root / key / f"{uuid.uuid4().hex}.part"
        try:
            actual = await asyncio.to_thread(store_dwg, result.file, temp)
            if actual != sha256:
                raise HTTPException(422, "回传文件校验失败")
            with closing(connect()) as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT state,result_hash,sha256 FROM jobs WHERE id=?", (key,)
                ).fetchone()
                if actual == row["sha256"]:
                    raise HTTPException(422, "回传文件与原始底图相同，请检查绘制结果")
                if row["state"] == "completed" and row["result_hash"] == actual:
                    return {"ok": True}
                if row["state"] in ("completed", "failed"):
                    raise HTTPException(409, "任务已结束")
                temp.replace(root / key / "result.dwg")
                db.execute(
                    "UPDATE jobs SET state='completed',detail='',result_hash=? WHERE id=?",
                    (actual, key),
                )
                db.commit()
        finally:
            temp.unlink(missing_ok=True)
        return {"ok": True}

    @app.get("/api/jobs/{key}/result", dependencies=[Depends(owner)])
    async def download(key: Id):
        with closing(connect()) as db:
            if not db.execute(
                "SELECT id FROM jobs WHERE id=? AND state='completed'", (key,)
            ).fetchone():
                raise HTTPException(404)
        return FileResponse(root / key / "result.dwg", filename=f"draft-{key[:8]}.dwg")

    @app.websocket("/api/connect")
    async def channel(socket: WebSocket):
        credentials = identity(socket)
        if not credentials:
            await socket.close(code=1008)
            return
        target = credentials["id"]
        await socket.accept()
        try:
            while True:
                beat = Heartbeat.model_validate_json(
                    await asyncio.wait_for(socket.receive_text(), timeout=45)
                )
                report = beat.progress
                with closing(connect()) as db:
                    if not db.execute(
                        "UPDATE devices SET seen=?,environment=? WHERE id=?",
                        (time.time(), beat.environment.model_dump_json(), target),
                    ).rowcount:
                        await socket.close(code=1008)
                        return
                    if report:
                        db.execute(
                            """UPDATE jobs SET state=?,detail=? WHERE id=? AND device=?
                                      AND state NOT IN ('completed','failed')""",
                            (report.state, report.detail, report.id, target),
                        )
                    job = db.execute(
                        """SELECT id,plan,sha256 FROM jobs WHERE device=?
                                        AND state NOT IN ('completed','failed')
                                        ORDER BY created, rowid LIMIT 1""",
                        (target,),
                    ).fetchone()
                if job and (not report or report.id != job["id"]):
                    await socket.send_json(dict(job, plan=json.loads(job["plan"])))
                else:
                    await socket.send_json(None)
        except WebSocketDisconnect:
            return
        except (ValidationError, TimeoutError):
            await socket.close(code=1008)

    return app


if __name__ == "__main__":
    home = Path.home() / ".drawpivot" / "server"
    key = os.getenv("DRAW_PIVOT_KEY") or secrets.token_urlsafe(32)
    if not os.getenv("DRAW_PIVOT_KEY"):
        print(f"本次启动的工作区密钥（请勿分享） {key}", flush=True)
    uvicorn.run(create_app(home, key), host="127.0.0.1", port=8765)
