from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
    prompt_path: Path = Path("config/prompt.md")

    # Business timezone: decides what "today" means in the prompt
    timezone: str = "Asia/Ulaanbaatar"

    # LLM
    agent_model: str = "gpt-6-luna"
    reasoning_effort: Literal["low", "medium", "high"] = "medium"
    # Streams the model's reasoning summaries as `reasoning` events. OpenAI requires a verified
    # organization for these; with an unverified one every run fails, hence off by default.
    reasoning_summary: Literal["none", "auto", "concise", "detailed"] = "none"
    max_turns: int = 20
    max_charts_per_answer: int = 3
    max_chart_points: int = 60  # bars, points or slices along the x axis

    # Conversation history fed back to the model
    history_turns: int = 5  # most recent completed turns
    history_answer_max_chars: int = 4000  # each past answer is cut to this length

    # Database
    db_pool_min_size: int = 1
    db_pool_max_size: int = 10
    db_command_timeout_s: float = 30  # asyncpg default timeout per command
    statement_timeout_ms: int = 15_000  # Postgres timeout for model-written queries
    max_results_rows: int = 100

    # API listing limits
    conversation_list_limit: int = 50
    turn_list_limit: int = 100

    # Observability: serve the stream viewer page at /viewer/
    stream_viewer: bool = False

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"TIMEZONE is not a known IANA zone: {value!r}") from error
        return value

    @field_validator("jwt_secret")
    @classmethod
    def _secret_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET not long enough.")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]  # fields come from the environment
