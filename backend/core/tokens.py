"""签发和校验访问令牌，生成一次性刷新凭据。"""

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt

from backend.core.config import Settings
from backend.core.security import token_digest

ISSUER = "draw-pivot"
AUDIENCE = "draw-pivot-api"


@dataclass(frozen=True, repr=False)
class TokenPair:
    """封装签发的令牌和绝对期限，避免在日志中展示凭据。"""

    access: str
    refresh: str
    access_expires: datetime
    refresh_expires: datetime


class TokenService:
    """集中管理 JWT 签名、有效期和身份声明校验。"""

    def __init__(self, settings: Settings):
        """固定受信任的算法和签名密钥，拒绝由客户端选择算法。"""
        self.settings = settings

    @staticmethod
    def new_refresh_token() -> str:
        """生成带版本前缀的随机刷新令牌，便于与访问令牌区分。"""
        return "r1." + secrets.token_urlsafe(32)

    @staticmethod
    def refresh_digest(token: str | None) -> str | None:
        """过滤空值和旧会话凭据，仅以新格式令牌的摘要查询数据库。"""
        return token_digest(token) if token and token.startswith("r1.") else None

    def issue(self, user_id: UUID, session_id: UUID, refresh: str, deadline: datetime) -> TokenPair:
        """绑定用户与会话，确保访问令牌的有效期不会超出本次登录期限。"""
        now = datetime.now(UTC)
        ttl = timedelta(minutes=self.settings.jwt_access_token_expire_minutes)
        expires = min(now + ttl, deadline)
        access = jwt.encode(
            {
                "iss": ISSUER,
                "aud": AUDIENCE,
                "sub": str(user_id),
                "sid": str(session_id),
                "jti": str(uuid4()),
                "iat": now,
                "exp": expires,
            },
            self.settings.jwt_secret_key.get_secret_value(),
            algorithm=self.settings.jwt_algorithm,
        )
        return TokenPair(access, refresh, expires, deadline)

    def verify(self, access: str | None) -> tuple[UUID, UUID] | None:
        """仅从通过签名、签发方、受众和时效校验的令牌中提取用户与会话编号。"""
        if not access:
            return None
        try:
            claims = jwt.decode(
                access,
                self.settings.jwt_secret_key.get_secret_value(),
                algorithms=[self.settings.jwt_algorithm],
                issuer=ISSUER,
                audience=AUDIENCE,
                options={"require": ["iss", "aud", "sub", "sid", "jti", "iat", "exp"]},
            )
            return UUID(claims["sub"]), UUID(str(claims["sid"]))
        except (jwt.InvalidTokenError, ValueError, TypeError):
            return None
