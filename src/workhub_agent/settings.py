from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    """Runtime settings, read from .env variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Secrets
    openai_api_key: SecretStr
    database_url: SecretStr
    jwt_secret: SecretStr
    jwt_require_exp: bool = True

    # Files
    schema_config_path: Path = Path("config/database.yaml")
    run_log_active: bool = False
    run_log_dir: Path = Path("logs")

    # LLM
    agent_model: str = "gpt-4.1-mini"
    reasoning_effort: Literal["none", "low", "medium", "high"] = "none"
    max_turns: int = 10

    # Database
    db_pool_min_size: int = 1
    db_pool_max_size: int = 5
    statement_timeout_ms: int = 15_000
    max_results_rows: int = 50

    @field_validator("jwt_secret")
    @classmethod
    def _secret_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET not long enough.")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()