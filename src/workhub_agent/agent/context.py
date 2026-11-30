from dataclasses import dataclass, field

import asyncpg

from workhub_agent.auth import UserClaims
from workhub_agent.data.config import DatabaseConfig
from workhub_agent.models import ChartSpec, SavedResult
from workhub_agent.settings import Settings


@dataclass
class AgentDeps:
    """Everything a tool needs at runtime. Passed to the SDK as `context` and is never shown to the LLM."""

    pool: asyncpg.Pool
    db_config: DatabaseConfig
    settings: Settings
    user: UserClaims
    # Per answer dashboard data.
    # Empty at the start of a question.
    results: dict[str, SavedResult] = field(default_factory=dict)
    charts: list[ChartSpec] = field(default_factory=list)
