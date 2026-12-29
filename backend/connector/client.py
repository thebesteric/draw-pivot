import asyncio
import logging
from urllib.parse import urlsplit

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException

from backend.shared.protocol import Heartbeat, Progress, Task

from .workstation import Workstation

log = logging.getLogger(__name__)


def server_url(value: str) -> str:
    url = urlsplit(value)
    if (
        not url.hostname
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or url.scheme not in ("https", "http")
    ):
        raise ValueError("请输入不含路径、凭据和参数的工作区地址")
    if url.scheme == "http" and url.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("远程工作区必须使用 HTTPS")
    return f"{url.scheme}://{url.netloc}"


class Connector:
    def __init__(self, station: Workstation, interval: float = 2):
        self.station = station
        self.interval = interval
        self.progress = None

    def report(self, message: Progress):
        if self.progress != message:
            log.info("任务 %s %s %s", message.id, message.state, message.detail)
        self.progress = message

    async def execute(self, task: Task, client: httpx.Client):
        for attempt in range(4):
            try:
                self.report(Progress(id=task.id, state="preparing"))
                drawing = await asyncio.to_thread(self.station.stage, task, client)
                while True:
                    progress, output = await asyncio.to_thread(
                        self.station.check, task, drawing
                    )
                    self.report(progress)
                    if output:
                        await asyncio.to_thread(
                            self.station.upload, task, output, client
                        )
                        log.info("任务已回传 %s", task.id)
                        self.progress = None
                        return
                    await asyncio.sleep(self.interval)
            except httpx.HTTPError as error:
                if attempt < 3 and (
                    not isinstance(error, httpx.HTTPStatusError)
                    or error.response.status_code >= 500
                ):
                    await asyncio.sleep(2**attempt)
                    continue
                detail = "文件传输失败，请检查连接和工作区权限"
            except ValueError as error:
                detail = str(error)[:400]
            except Exception:
                log.exception("任务执行异常 %s", task.id)
                detail = "工作站异常，请检查本地日志"
            self.report(Progress(id=task.id, state="failed", detail=detail))
            return

    async def run(self, server: str, token: str):
        base = server_url(server)
        url = base.replace("http", "ws", 1) + "/api/connect"
        headers = {"Authorization": f"Bearer {token}"}
        worker = None
        delay = 1
        with httpx.Client(
            base_url=base, headers=headers, timeout=60, trust_env=False
        ) as client:
            try:
                while True:
                    try:
                        async with connect(
                            url,
                            additional_headers=headers,
                            proxy=None,
                            max_size=2_000_000,
                        ) as socket:
                            log.info("已连接工作区 %s", base)
                            next_check = 0
                            while True:
                                now = asyncio.get_running_loop().time()
                                if now >= next_check:
                                    environment = await asyncio.to_thread(
                                        self.station.environment
                                    )
                                    next_check = now + 8
                                beat = Heartbeat(
                                    environment=environment, progress=self.progress
                                )
                                await socket.send(beat.model_dump_json())
                                message = await asyncio.wait_for(
                                    socket.recv(), timeout=20
                                )
                                delay = 1
                                if message != "null" and (not worker or worker.done()):
                                    task = Task.model_validate_json(message)
                                    worker = asyncio.create_task(
                                        self.execute(task, client)
                                    )
                                await asyncio.sleep(self.interval)
                    except (OSError, WebSocketException) as error:
                        if isinstance(
                            error, InvalidStatus
                        ) and error.response.status_code in (401, 403):
                            raise ValueError("设备已解绑，请重新配对") from error
                        log.warning("连接中断，%s 秒后重连", delay)
                        await asyncio.sleep(delay)
                        delay = min(30, delay * 2)
            finally:
                if worker and not worker.done():
                    worker.cancel()
                    await asyncio.gather(worker, return_exceptions=True)
