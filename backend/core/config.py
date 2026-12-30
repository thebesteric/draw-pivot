from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """从环境变量和项目根目录的 .env 文件读取应用、数据库及会话配置。"""

    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,
    )

    # ========= 应用配置 =========
    app_host: str = Field(default="127.0.0.1", description="后端服务监听地址")
    app_port: int = Field(default=8000, ge=1, le=65535, description="后端服务监听端口")
    web_port: int = Field(default=5173, ge=1, le=65535, description="前端开发服务器监听端口")

    # ========= 数据库配置 =========
    db_host: str = Field(default="127.0.0.1", description="PostgreSQL 服务器地址")
    db_port: int = Field(default=5432, ge=1, le=65535, description="PostgreSQL 服务端口")
    db_name: str = Field(default="draw_pivot", description="应用连接的数据库名称")
    db_user: str = Field(default="draw_pivot", description="数据库登录用户名")
    db_password: SecretStr = Field(default=SecretStr(""), description="数据库登录密码")

    # ========= 会话配置 =========
    jwt_secret_key: SecretStr = Field(min_length=32, description="签发和验证 JWT 访问令牌的密钥")
    jwt_algorithm: Literal["HS256"] = Field(default="HS256", description="JWT 签名和验签算法")
    jwt_access_token_expire_minutes: int = Field(default=15, gt=0, description="访问令牌最长有效期，单位为分钟")
    jwt_refresh_token_expire_minutes: int = Field(
        default=480,
        gt=0,
        description="从首次登录起允许刷新令牌的总时长，单位为分钟，轮换令牌不延长此期限",
    )

    @property
    def database_url(self) -> URL:
        """用独立的连接参数构造数据库地址，保留密码中的特殊字符。"""
        return URL.create(
            "postgresql+asyncpg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    """缓存进程内的配置实例，供服务入口和请求依赖复用。"""
    return Settings()
