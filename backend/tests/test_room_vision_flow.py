"""离线验证局部线稿、异步视觉建议、缓存和房间接口的权限边界。"""

import asyncio
import base64
import hashlib
import json
from io import BytesIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image

from backend.adapters.cad.vision_crop import crop
from backend.core.config import get_settings
from backend.domain.cad import Bounds
from backend.domain.room import RoomPoint
from backend.main import app
from backend.schemas.cad import SvgEntity
from backend.schemas.room_vision import VisionFinding, VisionRequest
from backend.services.errors import ServiceError
from backend.services.room_vision import VisionReviews
from backend.storage.schema import DrawingScope, ProjectMember
from backend.tests.test_projects import PROJECTS, project_api, requires_db
from backend.tests.test_room_vision import ANSWER, response

FINDING = VisionFinding(category="other_furniture", evidence="独立矩形", uncertainty="也可能是结构构件")
POINT = RoomPoint(sha256="a" * 64, unit="mm", point=(3000, 2000))
REQUEST = VisionRequest(scope=POINT, source="A/2")


@pytest.fixture
def configured(monkeypatch):
    """使用保留测试域名和本地替身，不读取真实提供方的凭据。"""
    monkeypatch.setenv("AI_ROOM_VISION_ENABLED", "true")
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("AI_OPENAI_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("AI_OPENAI_API_KEY", "local-test")
    monkeypatch.setenv("AI_OPENAI_MODEL", "test-model")
    monkeypatch.setenv("AI_TIMEOUT_SECONDS", "5")


def drawing(side=600.0):
    """构造有完整实例路径的多段线，由边长控制实际裁图差异。"""
    entity = SvgEntity(
        id="A/2",
        handle="A",
        kind="POLYLINE",
        layer="WALL",
        style_id=0,
        bounds=Bounds(min=(0, 0), max=(side, side)),
        path=f"M0,0 {side},0 {side},{side} 0,{side} 0,0",
    )
    return SimpleNamespace(entities=[entity], layers=[], styles=[SimpleNamespace(layers=("WALL",))])


def test_crop_scale_and_visibility():
    """米制和毫米制同尺寸轮廓具有相同像素，关闭层和超出窗口的目标不得发送。"""
    normal = crop(drawing(), "A/2")
    assert crop(drawing(0.6), "A/2", scale=1000) == normal
    with Image.open(BytesIO(normal)) as image:
        assert image.size == (640, 640) and not image.info and image.mode == "RGB"
    hidden = drawing()
    hidden.layers.append(SimpleNamespace(name="WALL", off=True))
    with pytest.raises(ValueError):
        crop(hidden, "A/2")
    with pytest.raises(ValueError):
        crop(drawing(5000), "A/2")


def test_cache_and_fallback(configured, monkeypatch):
    """成功和无结论可以复用，刷新失败不覆盖旧结果，关闭、路由变化和项目切换不串缓存。"""
    predict = Mock(return_value=FINDING)
    reviews = VisionReviews(predict)
    project, file = uuid4(), uuid4()

    async def check():
        """在同一事件循环内检查不同模型和图纸版本。"""
        args = project, file, REQUEST, drawing(), 1
        assert (await reviews.review(*args)).cache == "miss"
        assert (await reviews.review(*args)).cache == "hit"
        assert predict.call_count == 1
        await reviews.review(uuid4(), *args[1:])
        await reviews.review(project, file, REQUEST, drawing(700), 1)
        await reviews.review(project, file, REQUEST.model_copy(update={"scope": POINT.model_copy(update={"sha256": "b" * 64})}), drawing(), 1)
        monkeypatch.setenv("AI_OPENAI_MODEL", "new-route")
        await reviews.review(*args)
        assert predict.call_count == 5
        predict.return_value = FINDING.model_copy(update={"category": "unknown"})
        fresh = REQUEST.model_copy(update={"refresh": True})
        value = await reviews.review(project, file, fresh, drawing(), 1)
        assert value.status == "unknown" and value.cache == "refresh"
        predict.side_effect = ServiceError("AI_REQUEST", "Private error.")
        failed = await reviews.review(project, file, fresh, drawing(), 1)
        assert failed.status == "unavailable" and not failed.finding
        assert (await reviews.review(*args)).status == "unknown"
        assert (await reviews.review(project, file, REQUEST, drawing(6000), 1)).status == "crop_failed"
        monkeypatch.setenv("AI_ROOM_VISION_ENABLED", "false")
        assert (await reviews.review(*args)).status == "disabled"
        monkeypatch.setenv("AI_ROOM_VISION_ENABLED", "true")
        monkeypatch.setenv("AI_OPENAI_BASE_URL", "invalid")
        assert (await reviews.review(*args)).status == "unavailable"
        assert predict.call_count == 7

    asyncio.run(check())


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_model_transport(configured, monkeypatch, scheme):
    """使用正式模型工厂校验两种协议下的请求地址及最终发送的图像。"""
    monkeypatch.setenv("AI_OPENAI_BASE_URL", f"{scheme}://example.invalid/v1")
    calls = []

    def capture(client, request):
        """在传输层返回结构化响应，不接触外部网关。"""
        calls.append(request)
        return response(model="test-model")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", capture)
    reviews = VisionReviews()
    result = asyncio.run(reviews.review(uuid4(), uuid4(), REQUEST, drawing(), 1))
    assert result.status == "unknown" and result.finding.model_dump() == ANSWER
    assert len(calls) == 1 and str(calls[0].url) == f"{scheme}://example.invalid/v1/responses"
    content = json.loads(calls[0].content)["input"][0]["content"]
    assert content[1]["image_url"] == "data:image/png;base64," + base64.b64encode(crop(drawing(), "A/2")).decode()


def test_gateway_cache_isolation(configured, monkeypatch):
    """切换协议、路径或提供方均请求新建议，切回原地址仍能命中原缓存。"""
    predict = Mock(return_value=FINDING)
    url = "http://example.invalid/v1"

    async def check():
        """以相同模型名称和输入验证完整根地址和提供方均参与缓存隔离。"""
        reviews = VisionReviews(predict)
        args = uuid4(), uuid4(), REQUEST, drawing(), 1
        for address in (url, "https://example.invalid/v1", url + "/other"):
            monkeypatch.setenv("AI_OPENAI_BASE_URL", address)
            assert (await reviews.review(*args)).cache == "miss"
            assert str(predict.call_args.args[0].base_url) == address
            assert (await reviews.review(*args)).cache == "hit"
        monkeypatch.setenv("AI_PROVIDER", "deepseek")
        monkeypatch.setenv("AI_DEEPSEEK_BASE_URL", url)
        monkeypatch.setenv("AI_DEEPSEEK_MODEL", "test-model")
        monkeypatch.setenv("AI_DEEPSEEK_API_KEY", "local-test")
        assert (await reviews.review(*args)).cache == "miss"
        monkeypatch.setenv("AI_PROVIDER", "openai")
        monkeypatch.setenv("AI_OPENAI_BASE_URL", url)
        assert (await reviews.review(*args)).cache == "hit"
        assert predict.call_count == 4

    asyncio.run(check())


def test_timeout_and_capacity(configured, monkeypatch):
    """已超时但尚未退出的线程仍计入并发上限，不得用迟到回复污染缓存。"""
    monkeypatch.setenv("AI_TIMEOUT_SECONDS", "1")
    release = Event()

    def slow(settings, image):
        """模拟超过等待时限、稍后返回有效结论的网关。"""
        release.wait(5)
        return FINDING

    async def check():
        """四个独立目标超时后，新目标降级，同一目标不能重复发起。"""
        predict = Mock(side_effect=slow)
        reviews = VisionReviews(predict)
        args = [(uuid4(), uuid4(), REQUEST, drawing(), 1) for _ in range(5)]
        try:
            replies = await asyncio.gather(*(reviews.review(*a) for a in args[:4]))
            assert all(r.status == "unavailable" for r in replies)
            assert (await reviews.review(*args[4])).status == "busy"
            assert (await reviews.review(*args[0])).status == "unavailable"
            assert predict.call_count == 4
        finally:
            release.set()
        async with asyncio.timeout(2):
            while reviews.pending:
                await asyncio.sleep(0.01)
        assert not reviews.results
        assert (await reviews.review(*args[0])).cache == "miss"

    asyncio.run(check())


def test_concurrent_review(configured):
    """同一目标只调用一次，普通请求与刷新共享在途推断，取消发起者不影响其他等待者。"""
    started, release = Event(), Event()

    def predict(settings, image):
        """让工作线程等待，验证主事件循环在此期间能处理请求。"""
        started.set()
        assert release.wait(4)
        return FINDING

    async def check():
        """显式等待另一个请求进入合并流程再释放模型线程。"""
        model = Mock(side_effect=predict)
        reviews = VisionReviews(model)
        pid, fid = uuid4(), uuid4()
        args = pid, fid, REQUEST, drawing(), 1
        first = asyncio.create_task(reviews.review(*args))
        assert await asyncio.to_thread(started.wait, 3)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        loop = asyncio.get_running_loop()
        loop.call_later(0.3, release.set)
        second = await reviews.review(pid, fid, REQUEST.model_copy(update={"refresh": True}), drawing(), 1)
        assert second.cache == "merged" and second.finding == FINDING
        assert model.call_count == 1 and not reviews.pending
        assert (await reviews.review(*args)).cache == "hit"

    asyncio.run(check())


@requires_db
def test_vision_api(tmp_path, monkeypatch, configured):
    """验证真实 DWG 和隔离数据库中的点选、框选、批量与复核接口。"""
    monkeypatch.setenv("FILE_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("CAD_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    model = Mock(return_value=FINDING)
    reviews = VisionReviews(model)
    monkeypatch.setattr(app.state, "vision_reviews", reviews, raising=False)
    asyncio.run(check_api(monkeypatch, model))


async def check_api(monkeypatch, model):
    """缓存命中前必须核对身份、主图、实例和分组，复核前后的几何结果完全一致。"""
    async with project_api(monkeypatch) as (owner, other, sessions, _):
        pid = (await owner.post(PROJECTS, json={"name": "内环复核"})).json()["data"]["id"]
        base = f"{PROJECTS}/{pid}/files"
        content = (Path(__file__).parent / "fixtures/room_metric.dwg").read_bytes()
        files = {"file": ("room_metric.dwg", content)}
        upload = await owner.post(base, files=files, data={"category": "main_dwg"})
        url = base + "/" + upload.json()["data"]["id"] + "/rooms"
        endpoint = url + "/review-vision"
        basis = {"sha256": hashlib.sha256(content).hexdigest(), "unit": "m"}
        point = {**basis, "point": [415, 20]}
        initial = (await owner.post(url + "/recognize-point", json=point)).json()["data"]
        batch = (await owner.post(url + "/recognize-batch", json=basis)).json()["data"]
        item = next(i for i in batch["items"] if "3C" in i["review_sources"])
        assert initial["review_targets"][0]["source"] == "3C" and not model.called
        body = {"scope": point, "source": "3C"}
        result = (await owner.post(endpoint, json=body)).json()["data"]
        assert result["cache"] == "miss" and result["finding"] == FINDING.model_dump()
        trial = result["trial"]
        assert trial["status"] == "candidate" and trial["before"]["area_mm2"] is None
        assert trial["after"]["area_mm2"] == pytest.approx(24_000_000) and trial["after"]["corners"] == 4
        assert not trial["boundary_changed"] and not trial["openings_changed"]
        assert model.call_args.args[1].startswith(b"\x89PNG")
        for scope in ({**basis, "point": item["seed"]}, {**initial["scope"], "seed": None}):
            cached = (await owner.post(endpoint, json={**body, "scope": scope})).json()["data"]
            assert cached["cache"] == "hit" and cached["trial"] == trial
        assert (await other.post(endpoint, json=body)).status_code == 404
        other_id = UUID((await other.get("/api/v1/auth/me")).json()["data"]["id"])
        async with sessions.begin() as db:
            db.add(ProjectMember(project_id=UUID(pid), user_id=other_id, role="viewer"))
        assert (await other.post(endpoint, json=body)).status_code == 403
        assert (await owner.post(endpoint, json={**body, "source": "3B"})).json()["data"]["code"] == "ROOM_REVIEW_TARGET"
        assert (await owner.post(endpoint, json={**body, "scope": {**point, "sha256": "e" * 64}})).status_code == 409
        assert (await owner.post(endpoint, json={**body, "image": "untrusted"})).status_code == 422
        assert (await owner.post(url + "/recognize-point", json=point)).json()["data"] == initial
        assert not (await owner.get(url)).json()["data"]["rooms"] and model.call_count == 1
        groups = url.removesuffix("rooms") + "room-scopes"
        group = (await owner.post(groups, json={"floor": "一楼", "scheme": "初稿", "zone": "北区"})).json()["data"]
        assert (await owner.post(endpoint, json=body)).status_code == 404
        grouped = {**body, "group_id": group["id"], "group_version": group["version"]}
        assert (await owner.post(endpoint, json={**grouped, "group_version": 20})).status_code == 409
        model.return_value = FINDING.model_copy(update={"category": "column"})
        protected = (await owner.post(endpoint, json=grouped)).json()["data"]
        assert protected["cache"] == "miss" and protected["trial"] is None
        async with sessions.begin() as db:
            row = await db.get(DrawingScope, UUID(group["id"]))
            row.basis = {"unit": "mm", "calibration": None, "to_mm": [1, 0, 0], "to_source": [1, 0, 0]}
        mismatch = await owner.post(endpoint, json=grouped)
        assert mismatch.status_code == 409 and mismatch.json()["data"]["code"] == "SCOPE_SCALE"
        assert model.call_count == 2
        async with sessions.begin() as db:
            row = await db.get(DrawingScope, UUID(group["id"]))
            row.basis = None
        started, release = Event(), Event()

        def delayed(settings, image):
            """让模型在上传新主图后才返回，以验证二次权限和主图检查。"""
            started.set()
            release.wait(5)
            return FINDING

        model.side_effect = delayed
        late = asyncio.create_task(owner.post(endpoint, json={**grouped, "refresh": True}))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            await owner.post(base, files=files, data={"category": "main_dwg"})
        finally:
            release.set()
        assert (await late).status_code == 409
        assert (await owner.post(endpoint, json=grouped)).status_code == 409
        assert model.call_count == 3
