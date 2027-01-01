from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import AliasChoices, AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[2]


Provider = Literal["openai", "deepseek"]


class ModelSettings(BaseModel):
    """一次调用绑定的提供方配置，使用独立快照，避免跨网关混用凭据。"""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True, extra="forbid")

    provider: Provider = Field(description="模型提供方，决定接口协议与结构化输出策略")
    model: str = Field(min_length=1, pattern=r"^\S+$", description="请求时发送的模型名称或网关路由名")
    base_url: AnyHttpUrl = Field(description="该提供方的接口根地址，包含必要的版本路径")
    api_key: SecretStr = Field(repr=False, min_length=1, description="仅用于当前网关的访问凭据")
    timeout_seconds: int = Field(default=60, ge=1, le=180, description="模型请求超时秒数")

    @model_validator(mode="after")
    def validate_endpoint(self) -> Self:
        """排除嵌入凭据或附加查询参数的地址，拒绝空白令牌。"""
        url = self.base_url
        if url.username or url.password or url.query or url.fragment or not self.api_key.get_secret_value().strip():
            raise ValueError("Invalid model endpoint or credentials.")
        return self


class AISettings(BaseSettings):
    """按需加载模型路由，未启用模型时几何识别无需任何网关凭据。"""

    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8-sig",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
        populate_by_name=True,
    )

    ai_provider: Provider = Field(default="openai", description="当前选用的模型提供方")
    ai_room_vision_enabled: bool = Field(default=True, description="允许设计师主动请求房间内环视觉复核，关闭后仅保留几何与人工复核")
    ai_timeout_seconds: int = Field(
        default=60, ge=1, le=180, validation_alias=AliasChoices("AI_TIMEOUT_SECONDS", "VISION_TIMEOUT_SECONDS"), description="模型请求超时秒数"
    )
    ai_openai_model: str = Field(
        default="gpt-6.3-astra", validation_alias=AliasChoices("AI_OPENAI_MODEL", "VISION_MODEL"), description="OpenAI 模型名称"
    )
    ai_openai_base_url: str = Field(default="", description="OpenAI 接口根地址，选用时必填")
    ai_openai_api_key: SecretStr = Field(default=SecretStr(""), repr=False, description="OpenAI 网关凭据，选用时必填")
    vision_base_url: str = Field(default="", description="旧版视觉验证的 OpenAI 接口地址，仅与旧版密钥配对使用")
    vision_api_key: SecretStr = Field(default=SecretStr(""), repr=False, description="旧版视觉验证的访问凭据，仅与旧版地址配对使用")
    ai_deepseek_model: str = Field(default="deepseek-v4-pro", description="DeepSeek 模型或本地网关路由名")
    ai_deepseek_base_url: str = Field(default="", description="DeepSeek 接口根地址，选用时必填")
    ai_deepseek_api_key: SecretStr = Field(default=SecretStr(""), repr=False, description="DeepSeek 网关凭据，选用时必填")

    def resolve(self) -> ModelSettings:
        """按所选提供方解析 HTTP 或 HTTPS 地址，确保根地址和密钥成对使用。"""
        if self.ai_provider == "openai":
            model, url, key = self.ai_openai_model, self.ai_openai_base_url, self.ai_openai_api_key
            # 只有两项新配置均未填写时才沿用旧配置，避免新地址收到旧网关密钥。
            if not url and not key.get_secret_value():
                url, key = self.vision_base_url, self.vision_api_key
        else:
            model, url, key = self.ai_deepseek_model, self.ai_deepseek_base_url, self.ai_deepseek_api_key
        return ModelSettings(
            provider=self.ai_provider,
            model=model,
            base_url=url,
            api_key=key,
            timeout_seconds=self.ai_timeout_seconds,
        )


class CadToolSettings(BaseSettings):
    """单独加载 CAD 命令行工具配置，生成测试图纸时无需提供数据库或登录密钥。"""

    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,
    )

    cad_dwg2dxf_path: Path | None = Field(default=None, description="预览转换程序路径，省略时搜索本机平台目录和 PATH")
    cad_dxf2dwg_path: Path | None = Field(default=None, description="生成测试图纸的转换程序路径，省略时搜索本机平台目录和 PATH")


class Settings(CadToolSettings):
    """从环境变量和项目根目录的 .env 文件读取应用、数据库及会话配置。"""

    # ========= 应用配置 =========
    app_host: str = Field(default="127.0.0.1", description="后端服务监听地址")
    app_port: int = Field(default=8000, ge=1, le=65535, description="后端服务监听端口")
    web_port: int = Field(default=5173, ge=1, le=65535, description="前端开发服务器监听端口")

    # ========= 项目资料 =========
    file_storage_root: Path = Field(default=ROOT / "data" / "projects", description="项目原件目录，相对路径从项目根目录解析")
    max_upload_mb: int = Field(default=100, gt=0, description="单个项目文件大小上限，单位为 MiB")
    cad_project_font_mb: int = Field(default=256, ge=1, description="每个项目共享字体库容量上限，单位为 MiB")
    cad_personal_font_mb: int = Field(default=256, ge=1, description="每位用户个人字体库容量上限，单位为 MiB")
    cad_font_dir: Path = Field(default=Path("data/fonts/system"), description="系统预置字体目录，支持项目相对路径或绝对路径")
    cad_font_upload_dir: Path = Field(default=Path("data/fonts/uploads"), description="管理员、项目及个人上传的字体目录，支持项目相对路径或绝对路径")
    avatar_storage_dir: Path = Field(default=Path("data/avatars"), description="用户头像存储目录，支持项目相对路径或绝对路径")
    avatar_max_mb: int = Field(default=2, gt=0, le=10, description="单个用户头像大小上限，单位为 MiB")
    cad_timeout_seconds: int = Field(default=45, ge=1, le=150, description="单次图纸转换和提取的总时限，单位为秒")
    cad_memory_mb: int = Field(default=768, ge=128, description="单个解析子进程的内存上限，单位为 MiB")
    cad_max_entities: int = Field(default=80000, gt=0, description="单张预览允许的最大可见图元数，按图块展开后计算")
    cad_max_points: int = Field(default=800000, gt=0, description="单张预览的路径端点、控制点和文字锚点总数上限")
    cad_preview_mb: int = Field(default=40, gt=0, description="单张图纸预览结果的大小上限，单位为 MiB")
    cad_cache_enabled: bool = Field(default=True, description="是否复用 DWG 预览缓存及浏览器的图纸副本")
    cad_cache_dir: Path = Field(default=Path("data/cache/cad"), description="DWG 预览缓存专用目录，相对路径从项目根目录解析")
    cad_cache_memory_mb: int = Field(default=256, ge=0, description="每个后端进程的预览内存估算预算，单位 MiB，零表示关闭")
    cad_room_index_memory_mb: int = Field(default=64, ge=0, description="每个进程的房间空间索引缓存估算预算，单位 MiB，零表示不保留索引")
    cad_cache_disk_mb: int = Field(default=5120, ge=0, description="预览磁盘容量上限，单位 MiB，零表示关闭")
    cad_cache_ttl_hours: int = Field(default=168, gt=0, description="预览缓存从生成开始的有效期，单位为小时")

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
    jwt_refresh_token_expire_minutes: int = Field(default=480, gt=0, description="从首次登录起允许刷新令牌的总时长，单位为分钟，轮换令牌不延长此期限")

    @model_validator(mode="after")
    def validate_font_directories(self) -> Self:
        """防止将个人上传目录作为预置目录扫描，解析相对路径和目录链接后再比较。"""
        if (ROOT / self.cad_font_dir).resolve() == (ROOT / self.cad_font_upload_dir).resolve():
            raise ValueError("System and uploaded fonts must use separate directories.")
        return self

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
