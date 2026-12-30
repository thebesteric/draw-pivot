import secrets

import pytest

from backend.core.config import get_settings


@pytest.fixture(autouse=True)
def isolated_signing_key(monkeypatch):
    """为每个测试生成独立签名密钥，避免读取或依赖部署环境的密钥。"""
    monkeypatch.setenv("JWT_SECRET_KEY", secrets.token_urlsafe(48))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
