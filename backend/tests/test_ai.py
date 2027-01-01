"""检验模型工厂的提供方切换、凭据隔离及不同业务输出类型。"""

import json
import os

import httpx
import pytest
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.adapters.ai import StructuredModel, create_chat_model
from backend.core.config import AISettings
from backend.services.errors import ServiceError


class RoomName(BaseModel):
    """模拟房间名称提取，验证工厂无需依赖视觉复核类型。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(description="测试房间名称")


@pytest.fixture(autouse=True)
def isolate_model_environment(monkeypatch):
    """隔离进程中已加载的网关配置，避免本机环境覆盖测试文件或旧版配置。"""
    for name in tuple(os.environ):
        if name.upper().startswith(("AI_", "VISION_")):
            monkeypatch.delenv(name)


def test_provider_switch(tmp_path, monkeypatch):
    """只修改提供方开关即可切换整套模型、凭据和地址。"""
    path = tmp_path / "profile.env"
    path.write_text(
        "AI_PROVIDER=openai\nAI_OPENAI_BASE_URL=https://openai.invalid/v1\nAI_OPENAI_API_KEY=test-one\n"
        "AI_DEEPSEEK_MODEL=local-route\nAI_DEEPSEEK_BASE_URL=https://deepseek.invalid/router\nAI_DEEPSEEK_API_KEY=test-two\n",
        encoding="utf-8",
    )
    first = AISettings(_env_file=path).resolve()
    assert first.base_url.host == "openai.invalid" and first.api_key.get_secret_value() == "test-one"
    assert "test-one" not in repr(first)
    monkeypatch.setenv("AI_PROVIDER", "deepseek")
    second = AISettings(_env_file=path).resolve()
    assert second.model == "local-route" and second.base_url.host == "deepseek.invalid"
    assert second.api_key.get_secret_value() == "test-two" and "test-two" not in repr(second)


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_legacy_settings(monkeypatch, scheme):
    """原有视觉配置只供 OpenAI 使用，缺失 DeepSeek 凭据时拒绝创建。"""
    monkeypatch.setenv("VISION_BASE_URL", f"{scheme}://example.invalid/v1")
    monkeypatch.setenv("VISION_API_KEY", "previous")
    monkeypatch.setenv("VISION_MODEL", "local-openai")
    legacy = AISettings(_env_file=None, ai_provider="openai").resolve()
    assert legacy.model == "local-openai" and legacy.base_url.scheme == scheme
    with pytest.raises(ValidationError):
        AISettings(_env_file=None, ai_provider="deepseek", ai_deepseek_base_url="https://example.invalid").resolve()
    with pytest.raises(ValidationError):
        AISettings(_env_file=None, ai_provider="openai", ai_openai_base_url="https://changed.invalid").resolve()
    with pytest.raises(ValidationError):
        AISettings(_env_file=None, ai_provider="other")


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("count", [1, 2, 0])
def test_deepseek_tool_call(count, scheme):
    """两种协议均按原地址发送工具调用，接受网关别名并拒绝缺失或重复的回答。"""
    config = AISettings(
        _env_file=None, ai_provider="deepseek", ai_deepseek_api_key="local-test", ai_deepseek_base_url=f"{scheme}://example.invalid/router"
    ).resolve()

    def respond(request):
        """使用真实 SDK 发送到本地替身，校验无 Responses 参数混入。"""
        body = json.loads(request.content)
        assert str(request.url) == f"{scheme}://example.invalid/router/chat/completions"
        assert request.headers["authorization"] == "Bearer local-test"
        assert body["model"] == config.model
        assert "response_format" not in body and "store" not in body
        function = body["tools"][0]["function"]
        assert function["name"] == "RoomName" and function["strict"] is True
        calls = [
            {"id": f"call_{i}", "type": "function", "function": {"name": "RoomName", "arguments": json.dumps({"name": "test"})}} for i in range(count)
        ]
        message = {"role": "assistant", "content": "", "tool_calls": calls}
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "model": "local-flash",
                "object": "chat.completion",
                "created": 1,
                "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        chain = StructuredModel(config, client, RoomName)
        if count == 1:
            result = chain.invoke([HumanMessage(content="test")])
            assert result.value.name == "test" and result.response_model == "local-flash"
        else:
            with pytest.raises(ServiceError) as error:
                chain.invoke([HumanMessage(content="test")])
            assert error.value.code == "AI_OUTPUT"


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_redirect_blocked(scheme):
    """模型工厂拒绝允许自动跳转的外部连接池。"""
    config = AISettings(
        _env_file=None, ai_provider="openai", ai_openai_base_url=f"{scheme}://example.invalid/v1", ai_openai_api_key="local-test"
    ).resolve()
    with httpx.Client(follow_redirects=True) as client, pytest.raises(ServiceError) as error:
        create_chat_model(config, client)
    assert error.value.code == "AI_ENDPOINT"
