"""统一创建 LangChain 对话模型，集中管理提供方差异与调用生命周期。"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

import httpx
from agile.utils import LogHelper
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI
from langsmith import tracing_context
from openai import OpenAIError
from pydantic import BaseModel

from backend.core.config import AISettings, ModelSettings, Provider
from backend.services.errors import ServiceError

logger = LogHelper.get_logger(title="[AI_MODEL]")


@dataclass(frozen=True, slots=True)
class ModelProtocol:
    """声明提供方的接口协议、输出策略和网关是否允许返回实际路由目标。"""

    responses: bool
    method: Literal["json_schema", "function_calling"]
    allow_alias: bool


PROTOCOLS: dict[Provider, ModelProtocol] = {
    "openai": ModelProtocol(responses=True, method="json_schema", allow_alias=False),
    "deepseek": ModelProtocol(responses=False, method="function_calling", allow_alias=True),
}


@dataclass(frozen=True, slots=True)
class ModelReply[T: BaseModel]:
    """将已验证的业务数据与网关返回的模型名分开，避免并发请求共享可变状态。"""

    value: T
    response_model: str


def create_chat_model(settings: ModelSettings, client: httpx.Client, *, allow_http: bool = False) -> ChatOpenAI:
    """构建可复用的对话模型。调用方管理连接池，普通对话也可直接使用此工厂。"""
    if (settings.base_url.scheme != "https" and not allow_http) or client.follow_redirects:
        raise ServiceError("AI_ENDPOINT", "Unexpected model endpoint or redirect policy.")
    protocol = PROTOCOLS[settings.provider]
    # DeepSeek 路由仅使用 Chat Completions，不向其发送 Responses 专用参数。
    return ChatOpenAI(
        model=settings.model,
        api_key=settings.api_key,
        base_url=str(settings.base_url),
        http_client=client,
        use_responses_api=protocol.responses,
        timeout=settings.timeout_seconds,
        max_retries=0,
        store=False if protocol.responses else None,
    )


class StructuredModel[T: BaseModel]:
    """绑定任意 Pydantic 输出类型，复用一条无会话历史的 LangChain 调用链。"""

    def __init__(self, settings: ModelSettings, client: httpx.Client, schema: type[T], *, allow_http: bool = False):
        """只绑定一次输出模式，同一批请求共用模型和 HTTP 连接。"""
        self.settings = settings
        self.schema = schema
        self.protocol = PROTOCOLS[settings.provider]
        model = create_chat_model(settings, client, allow_http=allow_http)
        self.chain = model.with_structured_output(schema, method=self.protocol.method, strict=True, include_raw=True)

    def invoke(self, messages: Sequence[BaseMessage]) -> ModelReply[T]:
        """核对响应来源和结构，失败时仅提供稳定错误码，避免泄露模型输入输出。"""
        try:
            # 禁用远程追踪，原始消息和响应不进入项目日志。
            with tracing_context(enabled=False):
                result = self.chain.invoke(list(messages))
        except (ValueError, OutputParserException):
            raise ServiceError("AI_OUTPUT", "Invalid structured response.") from None
        except (OpenAIError, httpx.HTTPError) as exc:
            logger.warning(f"Model request failed: {self.settings.provider} {type(exc).__name__}")
            raise ServiceError("AI_REQUEST", "Model request failed.") from None

        raw = result["raw"]
        actual = raw.response_metadata.get("model_name")
        if not isinstance(actual, str) or not actual.strip() or (not self.protocol.allow_alias and actual != self.settings.model):
            raise ServiceError("AI_MODEL", "Unexpected response model.")
        # 工具模式只接受一次结构化回答，不能静默选用多份判断中的第一份。
        if self.protocol.method == "function_calling" and (len(raw.tool_calls) != 1 or raw.invalid_tool_calls):
            raise ServiceError("AI_OUTPUT", "Expected exactly one valid tool call.")
        if result["parsing_error"] or not isinstance(result["parsed"], self.schema):
            raise ServiceError("AI_OUTPUT", "Incomplete structured response.")
        return ModelReply(value=result["parsed"], response_model=actual)


@contextmanager
def open_structured_model[T: BaseModel](
    schema: type[T], settings: ModelSettings | None = None, *, allow_http: bool = False
) -> Iterator[StructuredModel[T]]:
    """为一次任务按需加载配置，结束或异常时统一释放同步 HTTP 连接。"""
    config = settings if settings is not None else AISettings().resolve()
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=config.timeout_seconds) as client:
        yield StructuredModel(config, client, schema, allow_http=allow_http)
