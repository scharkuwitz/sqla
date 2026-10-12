from dataclasses import dataclass

import asyncpg

from workhub_agent.config import DatabaseConfig
from workhub_agent.settings import Settings
from workhub_agent.auth import UserClaims

@dataclass
class AgentDeps:
    """Everything a tool needs at runtime. Passed to the SDK as `context` and is never shown to the LLM."""
    pool: asyncpg.Pool
    db_config: DatabaseConfig
    settings: Settings
    user_id: UserClaims