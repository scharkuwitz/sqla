from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    """Runtime settings, read from .env variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: SecretStr
    database_url: SecretStr

    schema_config_path: Path = Path("config/database.yaml")

    agent_model: str = "gpt-4.1-mini"
    reasoning_effort: Literal["none", "low", "medium", "high"] = "none"
    show_reasoning_summary: bool = False
    max_turns: int = 10

    db_pool_min_size: int = 1
    db_pool_max_size: int = 5
    statement_timeout_ms: int = 15_000
    max_results_rows: int = 50

@lru_cache
def get_settings() -> Settings:
    return Settings()