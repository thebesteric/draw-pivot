import argparse
import asyncio
from getpass import getpass

from agile.utils import LogHelper
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import get_settings
from backend.services.auth_service import AuthService
from backend.services.errors import Conflict
from backend.storage.database import create_engine
from backend.storage.sync import init_db_schema

logger = LogHelper.get_logger(title="[CREATE-USER]")


async def create_user(username: str, password: str):
    """确认数据库结构就绪后创建工作台账号，退出前释放连接池。"""
    engine = create_engine(get_settings())
    try:
        await init_db_schema(engine)
        async with AsyncSession(engine) as db:
            await AuthService(db).create_user(username, password)
    except Conflict as exc:
        message = "用户名已存在" if exc.code == "USERNAME_TAKEN" else "创建账号失败"
        logger.warning("%s code=%s", message, exc.code)
        raise SystemExit(1) from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="创建 Draw Pivot 用户")
    parser.add_argument("username")
    username = parser.parse_args().username.strip()
    if not 1 <= len(username) <= 64:
        parser.error("用户名需要 1 至 64 个字符")
    password = getpass("密码: ")
    if not 8 <= len(password) <= 256 or password != getpass("确认密码: "):
        parser.error("密码需要 8 至 256 个字符，两次输入必须一致")
    asyncio.run(create_user(username, password))
    logger.info("已创建用户 %s", username)
