import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from pydantic import ValidationError

from backend.core.config import Settings, get_settings
from backend.core.tokens import TokenService


def test_signing_config(monkeypatch):
    """拒绝空密钥、过短的密钥和不受支持的签名算法。"""
    for secret in ("", "too-short"):
        monkeypatch.setenv("JWT_SECRET_KEY", secret)
        with pytest.raises(ValidationError):
            Settings(_env_file=None)
    monkeypatch.setenv("JWT_SECRET_KEY", secrets.token_urlsafe(48))
    monkeypatch.setenv("JWT_ALGORITHM", "none")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_access_token_validation():
    """校验签名、身份和时间声明，阻止过期令牌及错误受众访问。"""
    settings = get_settings()
    service = TokenService(settings)
    key = settings.jwt_secret_key.get_secret_value()
    now = datetime.now(UTC)
    user_id, session_id = uuid4(), uuid4()
    deadline = now + timedelta(seconds=45)
    pair = service.issue(user_id, session_id, service.new_refresh_token(), deadline)
    assert pair.access_expires == deadline
    assert service.verify(pair.access) == (user_id, session_id)
    assert service.verify(pair.refresh) is None
    claims = jwt.decode(pair.access, key, algorithms=["HS256"], audience="draw-pivot-api")
    assert claims["exp"] == int(deadline.timestamp())
    assert service.verify(jwt.encode(claims, secrets.token_urlsafe(48), algorithm="HS256")) is None
    for changes in (
        {"exp": now - timedelta(seconds=1)},
        {"aud": "other"},
        {"iss": "other"},
        {"sid": "invalid"},
        {"sub": "invalid"},
    ):
        assert service.verify(jwt.encode(claims | changes, key, algorithm="HS256")) is None
    for field in ("exp", "sid", "sub", "iat", "jti"):
        incomplete = claims.copy()
        del incomplete[field]
        assert service.verify(jwt.encode(incomplete, key, algorithm="HS256")) is None
