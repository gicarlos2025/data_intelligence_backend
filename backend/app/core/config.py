from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    app_env: Literal["development", "test"] = "development"
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://di_api:di_api_local@127.0.0.1:5432/data_intelligence"
    )
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    dev_session_secret: SecretStr | None = None
    dev_session_seconds: int = Field(default=3600, ge=60, le=86_400)
    allowed_origins: list[str] = []
    cookie_secure: bool = False
    fixtures_dir: Path = PROJECT_ROOT / "fixtures" / "synthetic_datasets"
    storage_dir: Path = PROJECT_ROOT / ".dev-storage"
    otel_console_metrics: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
