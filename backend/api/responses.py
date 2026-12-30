"""约定接口的时间精度和统一错误响应。"""

from agile.web import R
from pydantic import BaseModel, Field

# R 默认只保留本地时间到秒，令牌期限和审计时间还需要微秒和时区偏移。
DATETIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%f%z"


class ErrorDetail(BaseModel):
    """保留稳定的业务错误码及处理上下文，供客户端判断后续操作。"""

    code: str = Field(description="标识具体失败原因的业务错误码")
    step: str = Field(description="请求失败时所在的处理步骤")
    object_ids: list[str] = Field(default_factory=list, description="与错误相关的对象编号列表")
    retryable: bool = Field(default=False, description="是否建议客户端稍后重试当前请求")


ERROR_RESPONSES = {status: {"model": R[ErrorDetail]} for status in (401, 403, 404, 409, 422, 500, 503)}
