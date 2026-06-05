from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    POSTGRES_HOST: str = "postgres"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "legislation"
    POSTGRES_PASSWORD: str = "legislation"
    POSTGRES_DB: str = "legislation_db"

    @property
    def DATABASE_URL(self) -> str:
        # I build the async DSN at runtime so host is always current
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def SYNC_DATABASE_URL(self) -> str:
        return (
            f"postgresql://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    LEGISLATION_BASE_URL: str = "https://www.legislation.gov.uk"
    REQUEST_TIMEOUT: int = 30
    RATE_LIMIT_DELAY: float = 0.5  # I throttle requests to respect the source
    MAX_RETRIES: int = 3

    LEGISLATION_TYPES: List[str] = ["ukpga", "uksi", "asp", "asc"]
    MAX_RESULTS_PER_PAGE: int = 20
    MAX_PAGES_PER_RUN: int = 5

    @field_validator("LEGISLATION_TYPES", mode="before")
    @classmethod
    def _split_types(cls, v: object) -> List[str]:
        # I accept both JSON arrays and comma-separated strings from env
        if isinstance(v, str):
            return [t.strip() for t in v.split(",") if t.strip()]
        return v

    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    LOG_LEVEL: str = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
