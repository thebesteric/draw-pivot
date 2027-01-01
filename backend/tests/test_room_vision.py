"""通过本地传输替身检查 LangChain 实际发出的 Responses 消息，无需联网和真实凭据。"""

import base64
import json

import httpx
import pytest
from pydantic import ValidationError

from backend.adapters.ai import ModelReply, StructuredModel
from backend.adapters.room_vision import PROMPT, RoomVisionReviewer
from backend.core.config import ModelSettings
from backend.schemas.room_vision import VisionFinding
from backend.services.errors import ServiceError

MODEL = "gpt-6.3-astra"
ANSWER = {"category": "unknown", "evidence": "仅可见孤立轮廓", "uncertainty": "缺少邻近图元"}


def settings(url="https://example.invalid/v1"):
    """构造与本机项目配置无关的测试提供方。"""
    return ModelSettings(provider="openai", model=MODEL, api_key="local-test", base_url=url)


def response(model=MODEL, answer=ANSWER):
    """构造最小 Responses 消息以覆盖真实 SDK 和结构化解析。"""
    content = {"type": "output_text", "text": json.dumps(answer), "annotations": []}
    return httpx.Response(
        200,
        json={
            "id": "resp_local",
            "object": "response",
            "created_at": 1,
            "model": model,
            "status": "completed",
            "output": [{"type": "message", "role": "assistant", "status": "completed", "id": "msg_local", "content": [content]}],
        },
    )


def test_review_request():
    """每次请求只含一张匿名图和统一提示，无文件名、预期答案或上轮对话。"""
    requests = []

    def capture(request):
        """拦截最终 HTTP 负载，验证协议及传输内容。"""
        assert str(request.url) == "https://example.invalid/v1/responses"
        requests.append(json.loads(request.content))
        return response()

    with httpx.Client(transport=httpx.MockTransport(capture)) as client:
        reviewer = RoomVisionReviewer(StructuredModel(settings(), client, VisionFinding))
        for data in [b"first", b"second"]:
            assert reviewer.review(data).value.model_dump() == ANSWER
            body = requests[-1]
            assert body["model"] == MODEL and body["store"] is False
            assert body["text"]["format"]["strict"] is True
            assert len(body["input"]) == 1
            text, image = body["input"][0]["content"]
            assert text == {"type": "input_text", "text": PROMPT}
            assert image["image_url"] == "data:image/png;base64," + base64.b64encode(data).decode()
    assert len(requests) == 2


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (response(answer={**ANSWER, "category": "delete"}), "AI_OUTPUT"),
        (response(model="other"), "AI_MODEL"),
        (response(answer={**ANSWER, "evidence": " "}), "VISION_OUTPUT"),
        (httpx.Response(503, text="private error"), "AI_REQUEST"),
    ],
)
def test_invalid_gateway_result(reply, code):
    """错误模型、空依据和网关失败均不提供可用建议，也不自动重试。"""
    attempts = []

    def fail(request):
        """记录实际尝试次数。"""
        attempts.append(1)
        return reply

    with httpx.Client(transport=httpx.MockTransport(fail)) as client, pytest.raises(ServiceError) as error:
        RoomVisionReviewer(StructuredModel(settings(), client, VisionFinding)).review(b"sample")
    assert error.value.code == code
    assert "private error" not in str(error.value)
    assert len(attempts) == 1


def test_endpoint_and_contract():
    """拒绝非 HTTP 系列地址和内嵌凭据，返回值不能携带修改图纸的指令。"""
    for url in ("ftp://example.invalid", "http://user@example.invalid", "https://example.invalid/v1?key=test"):
        with pytest.raises(ValidationError):
            settings(url)
    with pytest.raises(ValidationError):
        VisionFinding(**ANSWER, exclude=True)


def test_no_answer_or_identity_in_crops():
    """相同几何在不同编号、图层和文字内容下生成相同像素，只保留局部线条。"""
    pytest.importorskip("PIL")
    from types import SimpleNamespace

    from backend.domain.cad import Bounds
    from backend.schemas.cad import SvgEntity
    from scripts.room_vision_samples import crop

    target = SvgEntity(
        id="private",
        handle="A",
        layer="WALL",
        kind="LWPOLYLINE",
        style_id=0,
        bounds=Bounds(min=(0, 0), max=(600, 1200)),
        path="M0,0 600,0 600,1200 0,1200 0,0",
    )
    preview = SimpleNamespace(report=SimpleNamespace(source_unit="mm"), entities=[target], layers=[], styles=[SimpleNamespace(layers=())])
    original = crop(preview, "private")
    preview.entities = [target.model_copy(update={"id": "other", "layer": "0"}), target.model_copy(update={"kind": "TEXT", "text": "private"})]
    assert original == crop(preview, "other")
    preview.entities.append(target.model_copy(update={"id": "sofa", "kind": "LINE", "path": "M800,0 800,900"}))
    assert crop(preview, "other") != original
    assert crop(preview, "other", isolated=True) == original


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_cli_gateway(tmp_path, monkeypatch, scheme):
    """命令行只需显式开启联网，使用本地传输替身核对 TOML 网关协议。"""
    import sys

    from scripts import verify_room_vision as cli

    config = tmp_path / "gateway.toml"
    url = f"{scheme}://example.invalid/v1"
    config.write_text(
        f'model_provider="test"\nmodel="{MODEL}"\n[model_providers.test]\nwire_api="responses"\nbase_url="{url}"\nexperimental_bearer_token="test"\n',
        encoding="utf-8",
    )
    calls = []

    def capture(client, request):
        """拦截 SDK 请求，返回预期的结构化结果。"""
        calls.append(str(request.url))
        return response()

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", capture)
    monkeypatch.setattr(cli, "controls", lambda: [cli.Case("sample", b"sample", "unknown")])
    monkeypatch.setattr(sys, "argv", ["verify_room_vision", "--output-dir", str(tmp_path), "--codex-config", str(config), "--live"])
    assert cli.main() == 0
    assert calls == [url + "/responses"]


def test_dry_run_and_local_scores(tmp_path, monkeypatch):
    """默认不加载模型配置，方向对照沿用原始标签，未确认的建议不计为正确。"""
    pytest.importorskip("PIL")
    import sys
    from unittest.mock import Mock

    from scripts import verify_room_vision as cli

    monkeypatch.setattr(sys, "argv", ["verify_room_vision", "--output-dir", str(tmp_path)])
    monkeypatch.setattr(cli, "load_settings", Mock(side_effect=AssertionError("Network disabled.")))
    assert cli.main() == 0
    assert len(list(tmp_path.glob("*.png"))) == 3
    assert not (tmp_path / "results.json").exists()
    reviewer = Mock()
    reviewer.review.return_value = ModelReply(value=VisionFinding(**ANSWER), response_model=MODEL)
    cases = [cli.Case("unconfirmed", b"image", None), cli.Case("empty", b"outline", "unknown")]
    assert [row["match"] for row in cli.evaluate(cases, reviewer)] == [None, True]
    assert [call.args for call in reviewer.review.call_args_list] == [(b"image",), (b"outline",)]
    assert [case.expected for case in cli.orientations(cli.controls())] == ["column", "wall", "room"] * 2
