import argparse
import asyncio
from getpass import getpass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import get_settings
from backend.core.security import passwords
from backend.storage.database import create_engine
from backend.storage.schema import User
from backend.storage.sync import init_db_schema


async def create_user(username: str, password: str):
    engine = create_engine(get_settings())
    try:
        await init_db_schema(engine)
        async with AsyncSession(engine) as db:
            db.add(User(username=username, password_hash=passwords.hash(password)))
            await db.commit()
    except IntegrityError:
        raise SystemExit("用户名已存在") from None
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
    print(f"已创建用户 {username}")
