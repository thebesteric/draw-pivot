from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.adapters.cad.mock import MockCadAdapter
from backend.core.config import ROOT, Settings
from backend.main import app


def test_settings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert Settings.model_config["env_file"] == ROOT / ".env"
    env = tmp_path / "config.env"
    env.write_text(
        "APP_PORT=8888\nDB_PASSWORD='密@码:/%#'\nOTHER_KEY=ok", encoding="utf-8"
    )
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


def test_api_without_database(monkeypatch):
    initialize = AsyncMock()
    monkeypatch.setattr("backend.main.init_db_schema", initialize)
    with TestClient(app) as client:
        initialize.assert_awaited_once()
        assert client.get("/api/v1/health").json() == {"status": "ok"}
        response = client.get("/api/v1/auth/me")
        assert response.status_code == 401
        assert response.json()["message"] == "请重新登录"
        invalid = client.post("/api/v1/auth/login", json={"password": "private"})
        assert invalid.status_code == 422
        assert "private" not in invalid.text


def test_mock_does_not_write(tmp_path: Path):
    adapter = MockCadAdapter()
    report = adapter.inspect("file-id")
    assert report.source_id == "file-id"
    assert report.adapter == "mock"
    assert report.source_unit is None
    assert "generate" in report.issues[0].blocks
    path = tmp_path / "sample.dwg"
    with pytest.raises(NotImplementedError):
        adapter.write_dwg(path, {})
    assert not path.exists()
