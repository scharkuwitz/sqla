### Runtime and AgentDeps mirror each other
# Runtime is the kitchen, built once per app.
# AgentDeps is the order ticket, built per request
# by function `deps_for`.

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import asyncpg
from agents import Agent

from workhub_agent.agent.builder import build_agent, configure_openai
from workhub_agent.agent.context import AgentDeps
from workhub_agent.auth import UserClaims
from workhub_agent.data.config import DatabaseConfig, load_database_config
from workhub_agent.data.db import open_pool
from workhub_agent.data.schema import load_schema_text
from workhub_agent.migrate import check_schema
from workhub_agent.settings import Settings
from workhub_agent.store.conversations import ConversationStore

logger = logging.getLogger("workhub.runtime")


@dataclass(frozen=True)
class Runtime:
    """
    Long-living objects shared by every request.
    Returns custom AgentDeps across users.
    """

    settings: Settings
    db_config: DatabaseConfig
    pool: asyncpg.Pool
    store: ConversationStore
    agent: Agent[AgentDeps]

    def deps_for(self, user: UserClaims) -> AgentDeps:
        return AgentDeps(
            pool=self.pool, db_config=self.db_config, settings=self.settings, user=user
        )


@asynccontextmanager
async def open_runtime(settings: Settings) -> AsyncGenerator[Runtime]:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [pid %(process)d] %(name)s: %(message)s",
    )

    logger.info("✔️ Application runtime is being set up.")

    configure_openai(settings)
    db_config = load_database_config(settings.schema_config_path)

    logger.info("✔️ Database configuration read successfully.")

    async with open_pool(settings) as pool:
        logger.info("✔️ Database pool has been prepared.")
        store = ConversationStore(pool)

        await check_schema(pool)
        logger.info("✔️ Conversation database schema is up to date.")

        schema_text = await load_schema_text(pool, db_config)  # once per process
        agent = build_agent(settings, db_config, schema_text)
        logger.info("✔️ Agent has been built with no problem!")
        logger.info("Yielding runtime...")
        yield Runtime(settings=settings, db_config=db_config, agent=agent, pool=pool, store=store)
