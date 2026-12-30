import socket
from contextlib import asynccontextmanager
from http import HTTPStatus

import uvicorn
from agile.utils import LogHelper
from agile.web import R
from asyncpg import PostgresError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.exceptions import HTTPException

from backend.api.responses import ErrorDetail
from backend.api.v1 import router
from backend.core.config import get_settings
from backend.services.errors import (
    Conflict,
    Forbidden,
    NotFound,
    ServiceError,
    Unauthorized,
)
from backend.storage.database import create_engine
from backend.storage.sync import init_db_schema

logger = LogHelper.get_logger(title="[MAIN]")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时同步数据库结构并注册会话工厂，关闭时释放连接池。"""
    engine = create_engine(get_settings())
    try:
        logger.info("开始检查数据库及表结构")
        await init_db_schema(engine)
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        logger.info("数据库初始化完成")
        yield
    finally:
        await engine.dispose()
        logger.info("数据库连接池已释放")


class DrawPivotAPI(FastAPI):
    """让接口文档展示 R 的具体业务类型，隐藏仅用于序列化的内部字段。"""

    def openapi(self) -> dict:
        """生成并缓存与实际响应一致的接口文档。"""
        schema = super().openapi()
        for name, model in schema.get("components", {}).get("schemas", {}).items():
            if name.startswith("R_"):
                model.get("properties", {}).pop("datetime_format", None)
        return schema


# R 的自定义序列化器会丢失 data 的泛型定义，使用校验模式保留业务模型引用。
app = DrawPivotAPI(title="Draw Pivot", lifespan=lifespan, separate_input_output_schemas=False)
app.include_router(router)

# 仅向客户端展示已知错误码对应的提示，内部异常详情不进入响应。
_SERVICE_MESSAGES = {
    "INVALID_CREDENTIALS": "用户名或密码错误",
    "SESSION_REQUIRED": "请重新登录",
    "PROJECT_NOT_FOUND": "项目不存在或无权访问",
    "PROJECT_READ_ONLY": "你只有该项目的查看权限",
    "PROJECT_VERSION_CONFLICT": "项目已被修改，请刷新后重试",
    "PROJECT_HAS_OPEN_QUESTIONS": "请先处理未解决的问题",
    "PROJECT_HAS_ACTIVE_JOBS": "请等待设计任务结束后再标记完成",
}


def error_response(status: int, code: str, message: str, step: str, *, headers=None):
    """构造统一的错误响应，标明失败步骤和是否可以重试。"""
    # 业务错误码独立于数字状态码，便于区分同为 409 的不同冲突。
    result = R[ErrorDetail].error(
        code=status,
        http_status=HTTPStatus(status),
        message=message,
        data=ErrorDetail(code=code, step=step, retryable=status == 503),
    )
    if status < 500:
        logger.warning("请求失败 step=%s status=%s code=%s", step, status, code)
    return JSONResponse(status_code=status, headers=headers, content=result.model_dump(mode="json"))


@app.exception_handler(ServiceError)
async def service_error(request: Request, exc: ServiceError):
    """将业务异常映射为 HTTP 状态码和面向用户的中文提示。"""
    status = {Unauthorized: 401, Forbidden: 403, NotFound: 404, Conflict: 409}
    step = getattr(request.scope.get("endpoint"), "__name__", "request")
    message = _SERVICE_MESSAGES.get(exc.code, "请求未能完成，请稍后重试")
    headers = {"WWW-Authenticate": "Bearer"} if isinstance(exc, Unauthorized) else None
    return error_response(status.get(type(exc), 500), exc.code, message, step, headers=headers)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    """将框架抛出的 HTTP 异常转换为统一响应并保留原始响应头。"""
    step = request.scope.get("endpoint")
    return error_response(
        exc.status_code,
        f"HTTP_{exc.status_code}",
        exc.detail,
        getattr(step, "__name__", "request"),
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    """返回参数校验失败提示，避免泄露提交的敏感字段。"""
    # 不向客户端回显可能含密码的请求体。
    return error_response(422, "INVALID_REQUEST", "请求参数不符合要求", "validation")


@app.exception_handler(PostgresError)
@app.exception_handler(SQLAlchemyError)
@app.exception_handler(socket.gaierror)
@app.exception_handler(ConnectionError)
@app.exception_handler(TimeoutError)
async def database_error(request: Request, exc: Exception):
    """记录数据库故障类型，并向客户端返回服务暂不可用的提示。"""
    logger.error("数据库访问失败 error=%s", type(exc).__name__)
    return error_response(
        503,
        "DATABASE_UNAVAILABLE",
        "服务暂不可用，请检查数据库配置和表结构",
        "database",
    )


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """捕获未分类错误，避免把内部异常详情返回给客户端。"""
    step = getattr(request.scope.get("endpoint"), "__name__", "request")
    logger.error("未处理异常 step=%s error=%s", step, type(exc).__name__)
    return error_response(500, "INTERNAL_ERROR", "服务内部错误，请稍后重试", step)


if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(app, host=settings.app_host, port=settings.app_port)
