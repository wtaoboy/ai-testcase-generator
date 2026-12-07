"""Shared pytest fixtures for isolated database and API tests."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.infrastructure.database import init_db
from ai_testcase_generator.web.app import create_app


@pytest.fixture
def test_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{(data_dir / 'test.db').as_posix()}"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("LLM_PROVIDER", "local")
    monkeypatch.setenv("LLM_API_KEY", "")
    get_settings.cache_clear()
    return Settings(
        data_dir=data_dir,
        database_url=db_url,
        llm_provider="local",
    )


@pytest.fixture
def client(test_settings: Settings) -> Generator[TestClient, None, None]:
    init_db(test_settings)
    app = create_app(test_settings)
    with TestClient(app) as test_client:
        yield test_client
