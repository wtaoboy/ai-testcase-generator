"""Application settings loaded from environment variables and .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for local deployment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_host: str = Field(default="127.0.0.1")
    app_port: int = Field(default=8000, ge=1, le=65535)
    app_env: str = Field(default="local")

    data_dir: Path = Field(default=Path("./data"))
    database_url: str = Field(default="sqlite:///./data/app.db")
    max_upload_size_mb: int = Field(default=10, ge=1, le=100)

    llm_provider: str = Field(default="local")
    llm_api_key: SecretStr = Field(default=SecretStr(""))
    llm_base_url: str = Field(default="https://api.openai.com/v1")
    llm_model: str = Field(default="gpt-4o-mini")
    llm_fallback_models: str = Field(default="")
    llm_timeout_seconds: float = Field(default=45.0, ge=5.0, le=300.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    execution_timeout_seconds: int = Field(default=30, ge=5, le=300)

    adb_path: str = Field(default="adb")
    appium_server_url: str = Field(default="http://127.0.0.1:4723")

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def execution_dir(self) -> Path:
        return self.data_dir / "executions"

    @property
    def android_artifacts_dir(self) -> Path:
        return self.data_dir / "android_artifacts"

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.execution_dir.mkdir(parents=True, exist_ok=True)
        self.android_artifacts_dir.mkdir(parents=True, exist_ok=True)

    def has_api_key(self) -> bool:
        return bool(self.llm_api_key.get_secret_value().strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
