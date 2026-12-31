import argparse
import asyncio
import warnings
from getpass import GetPassWarning, getpass

from agile.utils import LogHelper
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import get_settings
from backend.core.security import ROOT_USERNAME
from backend.services.auth_service import AuthService
from backend.services.errors import Conflict
from backend.storage.database import create_engine
from backend.storage.sync import init_db_schema

logger = LogHelper.get_logger(title="[CREATE-USER]")


async def create_user(username: str, password: str):
    """仅命令行可显式创建 root，其他账号均按普通用户创建。"""
    engine = create_engine(get_settings())
    try:
        await init_db_schema(engine)
        async with AsyncSession(engine) as db:
            auth = AuthService(db)
            # 只接受精确的保留名称，不能通过普通用户接口设置管理身份。
            if username == ROOT_USERNAME:
                await auth.create_root(password)
            else:
                await auth.create_user(username, password)
    except Conflict as exc:
        message = {
            "USERNAME_TAKEN": "用户名已存在，未更改原账号",
            "USERNAME_RESERVED": "保留账号名请使用小写 root",
        }.get(exc.code, "创建账号失败")
        logger.warning("%s code=%s", message, exc.code)
        raise SystemExit(1) from None
    finally:
        await engine.dispose()


def main() -> None:
    """在可隐藏输入的终端中两次读取密码，禁止回退到明文输入。"""
    parser = argparse.ArgumentParser(description="创建 Draw Pivot 用户，指定 root 可创建超级管理员")
    parser.add_argument("username")
    username = parser.parse_args().username.strip()
    if not 1 <= len(username) <= 64:
        parser.error("用户名需要 1 至 64 个字符")
    try:
        # getpass 在不能关闭回显时默认会降级为普通输入，此处直接中止。
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("密码: ")
            if not 8 <= len(password) <= 256 or password != getpass("确认密码: "):
                parser.error("密码需要 8 至 256 个字符，两次输入必须一致")
    except (GetPassWarning, EOFError):
        parser.error("请在支持隐藏密码输入的交互式终端中运行")
    asyncio.run(create_user(username, password))
    logger.info("已创建用户 %s", username)


if __name__ == "__main__":
    main()
