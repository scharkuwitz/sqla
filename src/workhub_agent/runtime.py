### Runtime and AgentDeps mirror each other
# Runtime is the kitchen, built once per app.
# AgentDeps is the order ticket, built per request
# by function `deps_for`.

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import asyncpg
from agents import Agent

from workhub_agent.agent import build_agent, configure_openai
from workhub_agent.config import DatabaseConfig, load_database_config
from workhub_agent.db import open_pool
from workhub_agent.deps import AgentDeps
from workhub_agent.schema import load_schema_text
from workhub_agent.settings import Settings
from workhub_agent.logger import setup_run_log
from workhub_agent.auth import UserClaims

@dataclass(frozen=True)
class Runtime:
    """
    Long-living objects shared by every request.
    Returns custom AgentDeps across users.
    """
    settings: Settings
    db_config: DatabaseConfig
    pool: asyncpg.Pool
    agent: Agent[AgentDeps]

    def deps_for(self, user: UserClaims) -> AgentDeps:
        return AgentDeps(
            pool=self.pool, 
            db_config=self.db_config, 
            settings=self.settings, 
            user_id=user
        )
    

@asynccontextmanager
async def open_runtime(settings: Settings) -> AsyncGenerator[Runtime]:
    if settings.run_log_active:
        setup_run_log(settings.run_log_path)
        
    configure_openai(settings)
    db_config = load_database_config(settings.schema_config_path)
    
    async with open_pool(settings=settings) as pool:
        schema_text = await load_schema_text(pool, db_config) # once per process
        agent = build_agent(settings, db_config, schema_text)
        yield Runtime(
            settings=settings,
            db_config=db_config,
            agent=agent,
            pool=pool,
        )