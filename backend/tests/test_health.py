from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app


def test_health_ok_on_empty_config() -> None:
    client = TestClient(create_app())
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["marketplace_write_enabled"] is False
    assert set(body["folders"]) == {"DIR_MP_EXPORTS", "DIR_1C_EXPORTS", "DIR_FF_EXPORTS", "FILE_SKU_REF"}


def test_openapi_under_api_prefix() -> None:
    client = TestClient(create_app())
    assert client.get("/api/openapi.json").status_code == 200
    assert client.get("/api/docs").status_code == 200


def test_missing_folder_is_error_not_silent(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Пусто ≠ 0: недоступная папка — явная ошибка, а не «нет данных»
    from app import config

    monkeypatch.setenv("DIR_MP_EXPORTS", str(tmp_path / "нет-такой-папки"))
    config.get_settings.cache_clear()
    try:
        body = TestClient(create_app()).get("/api/health").json()
        assert body["folders"]["DIR_MP_EXPORTS"]["status"] == "error"
        assert body["status"] == "degraded"
    finally:
        config.get_settings.cache_clear()


def test_marketplace_write_cannot_be_enabled() -> None:
    with pytest.raises(ValidationError):
        Settings(marketplace_write_enabled=True)


def test_secrets_not_in_repr() -> None:
    s = Settings(ozon_api_key="very-secret-key", ym_api_key="another-secret")
    assert "very-secret-key" not in repr(s)
    assert "another-secret" not in repr(s)
