import socket
from contextlib import asynccontextmanager
from http import HTTPStatus

import uvicorn
from agile.utils import LogHelper
from agile.web import R
from anyio import to_thread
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
    InvalidMaterial,
    NotFound,
    ServiceError,
    StorageUnavailable,
    Unauthorized,
    UploadTooLarge,
)
from backend.services.font_service import initialize_fonts
from backend.services.preview_cache import PreviewCache
from backend.services.rbac_service import initialize_resources
from backend.storage.database import create_engine
from backend.storage.sync import init_db_schema

logger = LogHelper.get_logger(title="[APP]")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """同步表结构及业务资源目录，启动过程不创建账号或角色。"""
    settings = get_settings()
    engine = create_engine(settings)
    try:
        logger.info("开始检查数据库及表结构")
        await init_db_schema(engine)
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        app.state.preview_cache = PreviewCache(settings)
        if settings.cad_cache_enabled:
            await to_thread.run_sync(app.state.preview_cache.disk.cleanup)
        async with app.state.sessions() as db:
            await initialize_resources(db)
            await initialize_fonts(db, settings)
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
    "USERNAME_TAKEN": "用户名已存在",
    "USERNAME_RESERVED": "该用户名为命令行保留账号",
    "PASSWORD_UNCHANGED": "新密码不能与当前密码相同",
    "WRONG_PASSWORD": "当前密码错误",
    "ADMIN_REQUIRED": "只有管理员可以访问管理后台",
    "ROOT_REQUIRED": "只有 root 可以设置或管理其他管理员",
    "ACCOUNT_PROTECTED": "不能在后台管理本人或 root 账号，请在个人菜单修改本人密码",
    "USER_NOT_FOUND": "用户不存在",
    "ROLE_NOT_FOUND": "角色不存在",
    "RESOURCE_NOT_FOUND": "资源不存在",
    "RESOURCE_EXISTS": "资源名称或同类型资源标识已存在",
    "ROLE_EXISTS": "角色名称已存在",
    "AVATAR_INVALID": "头像仅支持有效的 PNG、JPG 或 WebP 图片",
    "AVATAR_TOO_LARGE": "头像文件大小超出限制，请上传不超过 2 MiB 的图片",
    "AVATAR_NOT_FOUND": "该用户尚未上传头像",
    "AVATAR_STORAGE": "头像存储暂不可用，请检查服务端存储目录",
    "PROFILE_UNCHANGED": "提交的姓名和手机号与当前生效资料一致，无需修改",
    "PROFILE_REQUEST_NOT_FOUND": "未找到对应的资料修改申请",
    "PROFILE_REQUEST_HANDLED": "该资料修改申请已被处理，请刷新列表",
    "PROJECT_COMPLETED": "项目已完成，请先重新打开项目再编辑",
    "ROOM_MAIN": "请在主图 DWG 中识别房间",
    "ROOM_NOT_FOUND": "房间不存在或已删除，请刷新房间列表",
    "SCOPE_NOT_FOUND": "分组不存在或已删除，请刷新房间列表",
    "SCOPE_CONFLICT": "分组已更新，请刷新房间列表后重试",
    "SCOPE_EXISTS": "同一楼层、区域和方案的分组已存在",
    "SCOPE_IN_USE": "请先转移或删除分组内的房间",
    "SCOPE_SCALE": "该分组的标定比例不同，请使用分组基准或新建分组",
    "SCOPE_OVERLAP": "变更后会与同层同方案的其他房间重叠，请先逐个调整房间分组",
    "PLAN_CONFLICT": "平面范围或复核记录已变化，请刷新分区后重新核对",
    "ROOM_STALE": "主图已更新，请在最新主图中重新框选",
    "ROOM_REVIEW_TARGET": "当前识别范围中没有可复核的该内环，请重新识别",
    "ROOM_CONFLICT": "房间已被其他人修改，请重新载入已确认版本后再校正",
    "ROOM_EXCLUSION": "排除的图元不在当前范围内或不是可用墙线，请重新定位图元",
    "ROOM_TOO_DENSE": "选区内线段或符号过多，请缩小到单个房间",
    "ROOM_CALIBRATION": "标定直线无效，请重新选择一条已知长度的直线",
    "ROOM_UNIT": "请先确认源图单位或标定直线",
    "ROOM_NAME": "请填写房间名称",
    "ROOM_BOUNDARY": "请检查房间边界是否闭合、越界、自交或存在重复顶点",
    "ROOM_OPENING": "洞口需要在同一条边内，起点小于终点且不能重叠",
    "FILE_TOO_LARGE": "文件超过单个文件的大小上限",
    "INVALID_FILE": "文件名、文件格式或资料类别不匹配，请检查后重试",
    "EMPTY_FILE": "不能上传空文件",
    "FILE_NOT_FOUND": "项目中未找到该文件",
    "CAD_FORMAT": "仅支持预览 DWG 图纸",
    "FONT_INVALID": "字体名称、格式或字形数据无效，请检查字体文件",
    "PROJECT_FONT_QUOTA": "项目字体库容量不足，请移除不再使用的项目字体",
    "FONT_QUOTA": "个人字体库容量不足，请删除不再需要的字体",
    "FONT_BLOCKED": "该字体已被管理员全局停用",
    "FONT_ACCESS": "当前账号无权执行字体操作",
    "FONT_TOO_LARGE": "单个字体文件不能超过 32 MiB",
    "FONT_LICENSE": "请确认有权使用该字体",
    "FONT_EXISTS": "同名字体或相同文件已登记，请在字体库中检查",
    "FONT_NOT_FOUND": "未找到该字体",
    "FONT_STORAGE": "字体文件不可用或内容已改变，请检查存储目录",
    "FONT_BUSY": "正在校验其他字体，请稍后重试",
    "CAD_UNAVAILABLE": "图纸解析服务不可用，请检查服务端 LibreDWG 配置",
    "CAD_INVALID": "DWG 解析失败，请检查原件是否完整或另存为兼容版本",
    "CAD_LIMIT": "转换文件或预览数据过大，请缩小图纸范围后重试",
    "CAD_MEMORY_LIMIT": "解析图纸时内存超限，请联系管理员检查解析服务内存配置",
    "CAD_BLOCK_LIMIT": "图块嵌套过深或展开次数过多，请检查重复和循环引用",
    "CAD_ENTITY_LIMIT": "图块展开后的可见图元数量超限，请关闭不需要的图层后重试",
    "CAD_POINT_LIMIT": "曲线控制点和折线顶点总数超限，请简化复杂曲线后重试",
    "CAD_TIMEOUT": "图纸解析超时，请简化后重试",
    "CAD_BUSY": "图纸解析服务繁忙，请稍后重试",
    "CAD_CHANGED": "原件与上传时的摘要不一致，已停止预览",
    "STORAGE_UNAVAILABLE": "文件存储暂不可用，请联系管理员检查原件目录",
    "INVALID_ATTACHMENTS": "请只引用当前项目中已有的资料",
    "MESSAGE_CONFLICT": "本次发送编号已用于其他消息，请重新提交",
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
    status = {
        Unauthorized: 401,
        Forbidden: 403,
        NotFound: 404,
        Conflict: 409,
        InvalidMaterial: 422,
        UploadTooLarge: 413,
        StorageUnavailable: 503,
    }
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
