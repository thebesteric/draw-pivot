import asyncio
import re
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from backend.adapters.cad.mock import MockCadAdapter
from backend.core.config import ROOT, Settings
from backend.main import app
from backend.services.auth_service import AuthService
from backend.services.errors import Unauthorized


def test_pydantic_field_descriptions():
    """检查已加载的项目模型及其派生类，确保每个字段都有中文说明。"""
    chinese = re.compile(r"[\u4e00-\u9fff]")
    pending = [BaseModel]
    visited = set()
    missing = []
    while pending:
        model = pending.pop()
        if model in visited:
            continue
        visited.add(model)
        # 先遍历继承链，避免跳过由第三方 BaseSettings 派生的项目配置类。
        pending.extend(model.__subclasses__())
        if not model.__module__.startswith("backend."):
            continue
        for name, field in model.model_fields.items():
            if not chinese.search(field.description or ""):
                missing.append(f"{model.__name__}.{name}")
    assert not missing, missing


def test_settings(tmp_path, monkeypatch):
    """验证环境变量优先级、特殊字符保留及敏感字段隐藏。"""
    monkeypatch.chdir(tmp_path)
    assert Settings.model_config["env_file"] == ROOT / ".env"
    env = tmp_path / "config.env"
    env.write_text("APP_PORT=8888\nDB_PASSWORD='密@码:/%#'\nOTHER_KEY=ok", encoding="utf-8")
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    monkeypatch.delenv("APP_PORT", raising=False)
    settings = Settings(_env_file=env)
    assert settings.app_port == 8888
    assert settings.database_url.password == "密@码:/%#"
    assert "密@" not in repr(settings)
    monkeypatch.setenv("APP_PORT", "9999")
    assert Settings(_env_file=env).app_port == 9999
    monkeypatch.setenv("APP_PORT", "65536")
    with pytest.raises(ValidationError):
        Settings(_env_file=env)


def test_session_error_language():
    """验证服务内部使用英文异常，错误码可供接口层映射中文提示。"""
    with pytest.raises(Unauthorized, match="A valid session is required") as error:
        asyncio.run(AuthService(AsyncMock()).current_user(None))
    assert error.value.code == "SESSION_REQUIRED"


def test_api_without_database(monkeypatch):
    """模拟数据库初始化，验证健康检查和未登录请求的错误响应。"""
    initialize = AsyncMock()
    monkeypatch.setattr("backend.main.init_db_schema", initialize)
    bootstrap = AsyncMock()
    monkeypatch.setattr("backend.main.initialize_resources", bootstrap)
    monkeypatch.setattr("backend.main.initialize_fonts", AsyncMock())
    with TestClient(app) as client:
        initialize.assert_awaited_once()
        bootstrap.assert_awaited_once()
        health = client.get("/api/v1/health").json()
        assert health["succeed"] is True
        assert health["code"] == health["http_status"] == 200
        assert health["data"] == {"status": "ok"}
        response = client.get("/api/v1/auth/me")
        assert response.status_code == 401
        assert response.json()["succeed"] is False
        assert response.json()["code"] == response.json()["http_status"] == 401
        assert response.json()["data"]["code"] == "SESSION_REQUIRED"
        assert response.json()["message"] == "请重新登录"
        # 管理接口与改密接口必须经过会话校验，匿名请求不能触发数据库写入。
        for path in ("users", "roles", "resources", "cad-fonts"):
            assert client.get(f"/api/v1/{path}").status_code == 401
        assert client.post("/api/v1/users", json={"username": "test", "password": "test-only"}).status_code == 401
        assert client.put("/api/v1/auth/password", json={}).status_code == 401
        invalid = client.post("/api/v1/auth/login", json={"password": "private"})
        assert invalid.status_code == 422
        assert invalid.json()["data"]["code"] == "INVALID_REQUEST"
        assert "private" not in invalid.text
        assert client.get("/api/v1/missing").json()["data"]["code"] == "HTTP_404"


def test_result_openapi():
    """确认成功与失败响应保留业务数据类型，文档不暴露内部序列化配置。"""
    spec = app.openapi()
    schemas = spec["components"]["schemas"]
    login = spec["paths"]["/api/v1/auth/login"]["post"]["responses"]
    for status, model in (("200", "LoginResponse"), ("422", "ErrorDetail")):
        ref = login[status]["content"]["application/json"]["schema"]["$ref"]
        fields = schemas[ref.split("/")[-1]]["properties"]
        assert "datetime_format" not in fields
        assert {"$ref": f"#/components/schemas/{model}"} in fields["data"]["anyOf"]


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (ConnectionError, 503, "DATABASE_UNAVAILABLE"),
        (RuntimeError, 500, "INTERNAL_ERROR"),
    ],
)
def test_server_error_result(monkeypatch, error, status, code):
    """验证数据库故障和未知异常均使用统一响应，拒绝回显异常详情。"""
    from backend.api.v1.auth import auth_service

    def fail():
        """抛出带有内部诊断信息的模拟故障。"""
        raise error("private diagnostics")

    # 在服务入口模拟故障，避免建立真实数据库连接。
    monkeypatch.setattr("backend.main.init_db_schema", AsyncMock())
    monkeypatch.setattr("backend.main.initialize_resources", AsyncMock())
    monkeypatch.setattr("backend.main.initialize_fonts", AsyncMock())
    monkeypatch.setitem(app.dependency_overrides, auth_service, fail)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer test"})
        body = response.json()
        assert response.status_code == body["code"] == body["http_status"] == status
        assert body["succeed"] is False and body["data"]["code"] == code
        assert body["data"]["retryable"] == (status == 503)
        assert "private diagnostics" not in response.text


def test_mock_does_not_write(tmp_path: Path):
    """验证模拟预检提示单位问题且未实现的写入不会生成文件。"""
    adapter = MockCadAdapter()
    report = adapter.inspect("file-id")
    assert report.source_id == "file-id"
    assert report.adapter == "mock"
    assert report.source_unit is None
    assert "generate" in report.issues[0].blocks
    path = tmp_path / "sample.dwg"
    with pytest.raises(NotImplementedError, match="DWG writing is not implemented"):
        adapter.write_dwg(path, {})
    assert not path.exists()
