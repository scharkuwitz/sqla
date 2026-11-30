from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

import asyncpg
from pydantic import BaseModel, Field

from workhub_agent.auth import UserClaims
from workhub_agent.charts import ChartSpec

SCHEMA_SQL = """

CREATE TABLE IF NOT EXISTS agent.conversations (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         bigint NOT NULL,
    company_id      bigint NOT NULL,
    title           text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    deleted_at      timestamptz
);

CREATE INDEX IF NOT EXISTS conversations_by_user
    ON agent.conversations (user_id, updated_at DESC) WHERE deleted_at is NULL;


CREATE TABLE IF NOT EXISTS agent.turns (
    id                  bigserial PRIMARY KEY,
    conversation_id     uuid NOT NULL REFERENCES agent.conversations(id),
    run_id              text NOT NULL UNIQUE,
    user_id             bigint NOT NULL,
    permission          smallint NOT NULL,
    question            text NOT NULL,
    answer              text,
    outcome             text NOT NULL CHECK (outcome in ('completed', 'failed', 'cancelled')),
    error               text,
    tools_used          text[] NOT NULL DEFAULT '{}',
    model_calls         int NOT NULL,
    input_tokens        int NOT NULL,
    output_tokens       int NOT NULL,
    duration_ms         int NOT NULL,
    worker_pid          int NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS turns_by_conversation ON agent.turns (conversation_id, id);

ALTER TABLE agent.turns ADD COLUMN IF NOT EXISTS charts jsonb NOT NULL DEFAULT '[]';
"""


class Conversation(BaseModel):
    id: UUID
    title: str | None
    created_at: datetime
    updated_at: datetime


class Turn(BaseModel):
    run_id: str
    question: str
    answer: str | None
    outcome: str
    created_at: datetime
    charts: list[ChartSpec] = Field(default_factory=list)


class TurnRecord(BaseModel):
    """Everything about one run."""

    run_id: str
    user_id: int
    permission: int
    question: str
    answer: str | None
    outcome: Literal["completed", "failed", "cancelled"]
    error: str | None = None
    tools_used: list[str]
    model_calls: int
    input_tokens: int
    output_tokens: int
    duration_ms: int
    worker_pid: int
    charts: list[ChartSpec] = Field(default_factory=list)


@dataclass(frozen=True)
class ConversationStore:
    pool: asyncpg.Pool

    async def ensure_schema(self) -> None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock(hashtext('workhub_agent.schema'))")
                await conn.execute(SCHEMA_SQL)

    async def create(self, user: UserClaims, title: str | None = None) -> Conversation:
        row = await self.pool.fetchrow(
            "INSERT INTO agent.conversations(user_id, company_id, title) VALUES ($1, $2, $3) "
            "RETURNING id, title, created_at, updated_at",
            user.user_id,
            user.company_id,
            title,
        )
        return Conversation.model_validate(dict(row))

    async def list_for(self, user_id: int, limit: int = 50) -> list[Conversation]:
        rows = await self.pool.fetch(
            "SELECT id, title, created_at, updated_at FROM agent.conversations "
            "WHERE user_id = $1 AND deleted_at is NULL ORDER BY updated_at DESC LIMIT $2",
            user_id,
            limit,
        )
        return [Conversation.model_validate(dict(row)) for row in rows]

    async def is_owner(self, conversation_id: UUID, user_id: int) -> bool:
        return await self.pool.fetchval(
            "SELECT EXISTS (SELECT 1 FROM agent.conversations "
            "WHERE id = $1 AND user_id = $2 AND deleted_at is NULL)",
            conversation_id,
            user_id,
        )

    async def turns(self, conversation_id: UUID, limit: int = 100) -> list[Turn]:
        rows = await self.pool.fetch(
            "SELECT run_id, question, answer, outcome, created_at, charts FROM agent.turns "
            "WHERE conversation_id = $1 ORDER BY id LIMIT $2",
            conversation_id,
            limit,
        )
        return [Turn.model_validate(dict(row)) for row in rows]

    async def history(self, conversation_id: UUID, limit: int) -> list[tuple[str, str]]:
        rows = await self.pool.fetch(
            """
            SELECT question, answer FROM (
                SELECT id, question, answer FROM agent.turns
                WHERE conversation_id = $1 AND outcome = 'completed'
                ORDER BY id DESC LIMIT $2
            ) AS recent ORDER BY id
            """,
            conversation_id,
            limit,
        )
        return [(row["question"], row["answer"]) for row in rows]

    async def save_turn(self, conversation_id: UUID, record: TurnRecord) -> None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    INSERT INTO agent.turns(conversation_id, run_id, user_id,
                        permission, question, answer, outcome, error, tools_used,
                        model_calls, input_tokens, output_tokens,
                        duration_ms, worker_pid, charts)
                    VALUES($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
                    """,
                    conversation_id,
                    record.run_id,
                    record.user_id,
                    record.permission,
                    record.question,
                    record.answer,
                    record.outcome,
                    record.error,
                    record.tools_used,
                    record.model_calls,
                    record.input_tokens,
                    record.output_tokens,
                    record.duration_ms,
                    record.worker_pid,
                    [chart.model_dump(mode="json") for chart in record.charts],
                )

                await conn.execute(
                    "UPDATE agent.conversations SET updated_at = now(), title = COALESCE(title, left($2, 80)) "
                    "WHERE id = $1",
                    conversation_id,
                    record.question,
                )

    async def soft_delete(self, conversation_id: UUID) -> None:
        await self.pool.execute(
            "UPDATE agent.conversations SET deleted_at = NOW() WHERE id = $1",
            conversation_id,
        )
