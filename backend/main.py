import logging
import socket
from contextlib import asynccontextmanager

import uvicorn
from asyncpg import PostgresError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.exceptions import HTTPException

from backend.api.v1 import router
from backend.core.config import get_settings
from backend.storage.database import create_engine
from backend.storage.sync import init_db_schema


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = create_engine(get_settings())
    try:
        await init_db_schema(engine)
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        yield
    finally:
        await engine.dispose()


app = FastAPI(title="Draw Pivot", lifespan=lifespan)
app.include_router(router)


def error_response(status: int, code: str, message: str, step: str, *, headers=None):
    return JSONResponse(
        status_code=status,
        headers=headers,
        content={
            "code": code,
            "message": message,
            "step": step,
            "object_ids": [],
            "retryable": status == 503,
        },
    )


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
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
    # 不向客户端回显可能含密码的请求体。
    return error_response(422, "INVALID_REQUEST", "请求参数不符合要求", "validation")


@app.exception_handler(PostgresError)
@app.exception_handler(SQLAlchemyError)
@app.exception_handler(socket.gaierror)
@app.exception_handler(ConnectionError)
@app.exception_handler(TimeoutError)
async def database_error(request: Request, exc: Exception):
    logging.getLogger(__name__).error("Database error: %s", type(exc).__name__)
    return error_response(
        503,
        "DATABASE_UNAVAILABLE",
        "服务暂不可用，请检查数据库配置和迁移状态",
        "database",
    )


if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(app, host=settings.app_host, port=settings.app_port)
