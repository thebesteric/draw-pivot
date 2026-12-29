import asyncio
import hashlib
import json
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from backend import cad
from backend.connector.client import Connector, server_url
from backend.connector.workstation import Workstation
from backend.server import create_app
from backend.shared.protocol import Task

OWNER = "test-workspace-" + "1" * 32
AUTH = {"Authorization": f"Bearer {OWNER}"}
PLAN = (Path(__file__).parents[2] / "examples/room.json").read_text()
SOURCE = b"AC1032-synthetic-drawing"
RESULT = SOURCE + b"-result"


def pair(client):
    code = client.post("/api/codes", headers=AUTH).json()["code"]
    request = {"code": code, "name": "测试工作站"}
    data = client.post("/api/pair", json=request).json()
    assert client.post("/api/pair", json=request).status_code == 403
    return data["id"], {"Authorization": "Bearer " + data["token"]}


def enqueue(client, device, plan=PLAN):
    return client.post(
        "/api/jobs",
        headers=AUTH,
        data={"target": device, "plan": plan},
        files={"source": ("平面图.dwg", SOURCE)},
    )


def test_workspace_access(tmp_path):
    with TestClient(create_app(tmp_path, OWNER)) as api:
        assert api.get("/api/dashboard").status_code == 401
        assert api.post("/api/codes").status_code == 401
        first, auth = pair(api)
        _, other = pair(api)
        assert api.get("/api/dashboard", headers=auth).status_code == 401
        assert enqueue(api, first, "{}").status_code == 422
        job = enqueue(api, first).json()["id"]
        path = f"/api/jobs/{job}"
        assert api.get(path + "/source", headers=other).status_code == 404
        assert api.get(path + "/source", headers=auth).content == SOURCE
        assert api.get(path + "/result", headers=AUTH).status_code == 404

        def upload(headers, blob, sha=None):
            return api.post(
                path + "/result",
                headers=headers,
                files={"result": ("r.dwg", blob)},
                data={"sha256": sha or hashlib.sha256(blob).hexdigest()},
            ).status_code

        assert upload(other, RESULT) == 404
        assert upload(auth, RESULT, "wrong") == 422
        assert upload(auth, SOURCE) == 422
        assert upload(auth, RESULT) == upload(auth, RESULT) == 200
        assert upload(auth, RESULT + b"other") == 409
        assert api.get(path + "/result", headers=AUTH).content == RESULT
        api.delete(f"/api/devices/{first}", headers=AUTH)
        assert api.get(path + "/source", headers=auth).status_code == 401


@pytest.mark.parametrize(
    "url", ["http://example.com", "https://user@server", "https://host/path"]
)
def test_reject_insecure_config(url):
    with pytest.raises(ValueError):
        server_url(url)


def test_invalid_source_never_reaches_cad(tmp_path, monkeypatch):
    queue = tmp_path / "queue"
    monkeypatch.setattr(cad, "default_submit", lambda: True)
    monkeypatch.setattr(cad, "queue_directory", lambda: queue)
    task = Task(
        id="c" * 32, sha256=hashlib.sha256(SOURCE).hexdigest(), plan=json.loads(PLAN)
    )
    station = Workstation(tmp_path)
    with (
        httpx.Client(
            base_url="http://localhost",
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, content=SOURCE + b"damaged")
            ),
        ) as api,
        pytest.raises(ValueError, match="完整性"),
    ):
        station.stage(task, api)
    assert not queue.exists()


def test_mac_resume_and_review(tmp_path, monkeypatch):
    monkeypatch.setattr(cad, "default_submit", lambda: False)
    task = Task(
        id="a" * 32, sha256=hashlib.sha256(SOURCE).hexdigest(), plan=json.loads(PLAN)
    )
    station = Workstation(tmp_path)
    with httpx.Client(
        base_url="http://localhost",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=SOURCE)),
    ) as api:
        drawing = station.stage(task, api)
        drawing.write_bytes(RESULT)
        assert Workstation(tmp_path).stage(task, api) == drawing
        assert drawing.read_bytes() == RESULT
        assert station.check(task, drawing)[0].state == "review"
        decision = drawing.parent / "decision.txt"
        decision.write_text("send")
        assert station.check(task, drawing)[1] == drawing
        decision.write_text("reject")
        with pytest.raises(ValueError):
            station.check(task, drawing)
        drawing.parent.rename(tmp_path / "removed")
        with pytest.raises(ValueError, match="未重复下发"):
            station.stage(task, api)


@pytest.fixture(name="server")
def local_server(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host, port = sock.getsockname()
        config = uvicorn.Config(
            create_app(tmp_path / "server", OWNER),
            log_level="error",
            ws="websockets-sansio",
        )
        service = uvicorn.Server(config)
        thread = threading.Thread(
            target=service.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(100):
                if service.started:
                    break
                time.sleep(0.05)
            assert service.started
            yield f"http://{host}:{port}"
        finally:
            service.should_exit = True
            thread.join(timeout=5)


def test_websocket_restart_and_upload(server, tmp_path, monkeypatch):
    queue = tmp_path / "queue"
    monkeypatch.setattr(cad, "default_submit", lambda: True)
    monkeypatch.setattr(cad, "queue_directory", lambda: queue)
    with httpx.Client(base_url=server, trust_env=False) as api:
        device, auth = pair(api)
        job = enqueue(api, device).json()["id"]
        token = auth["Authorization"].split()[1]

        async def work_until(expected):
            agent = Connector(Workstation(tmp_path / "client"), interval=0.05)
            runner = asyncio.create_task(agent.run(server, token))
            try:
                for _ in range(120):
                    await asyncio.sleep(0.05)
                    if runner.done():
                        runner.result()
                    dashboard = api.get("/api/dashboard", headers=AUTH).json()
                    if dashboard["jobs"][0]["state"] == expected:
                        assert dashboard["devices"][0]["online"]
                        return
                pytest.fail(str(dashboard))
            finally:
                runner.cancel()
                await asyncio.gather(runner, return_exceptions=True)

        asyncio.run(work_until("waiting_cad"))
        [folder] = queue.glob("dp-*")
        (folder / "ready").rename(folder / "running")
        asyncio.run(work_until("drawing"))
        assert [folder] == list(queue.glob("dp-*"))
        (folder / "result.dwg").write_bytes(RESULT)
        (folder / "status.json").write_text('{"ok": true}')
        asyncio.run(work_until("completed"))
        assert api.get(f"/api/jobs/{job}/result", headers=AUTH).content == RESULT
