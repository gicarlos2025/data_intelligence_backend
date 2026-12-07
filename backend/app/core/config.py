from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    app_env: Literal["development", "test", "production"] = "development"
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://di_api:di_api_local@127.0.0.1:5432/data_intelligence"
    )
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    dev_session_secret: SecretStr | None = None
    allowed_origins: list[str] = []
    cookie_secure: bool = False
    session_seconds: int = Field(default=28_800, ge=300, le=604_800)
    oidc_issuer: str = "https://accounts.google.com"
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_redirect_uri: str | None = None
    frontend_url: str = "/"
    fixtures_dir: Path = PROJECT_ROOT / "fixtures" / "synthetic_datasets"
    storage_dir: Path = PROJECT_ROOT / ".dev-storage"
    otel_console_metrics: bool = False

    @model_validator(mode="after")
    def _production_requires_safe_settings(self) -> "Settings":
        if self.app_env == "production":
            missing = [
                name
                for name, value in (
                    ("DEV_SESSION_SECRET", self.dev_session_secret),
                    ("OIDC_CLIENT_ID", self.oidc_client_id),
                    ("OIDC_CLIENT_SECRET", self.oidc_client_secret),
                    ("OIDC_REDIRECT_URI", self.oidc_redirect_uri),
                )
                if not value
            ]
            if missing or not self.cookie_secure:
                raise ValueError(
                    "Produção exige cookies seguros e: " + ", ".join(missing or ["configuração ok"])
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
