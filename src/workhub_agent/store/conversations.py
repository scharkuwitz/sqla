from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

import asyncpg
from pydantic import BaseModel, Field

from workhub_agent.auth import UserClaims
from workhub_agent.models import ChartSpec

SCHEMA = "agent"


@dataclass(frozen=True)
class TableRequirement:
    """What the store needs from one of its tables: the columns its queries touch and the
    table privileges its statements use."""

    columns: tuple[str, ...]
    privileges: tuple[str, ...]


# Keep in sync with the queries below. The app role is not expected to own these tables or to
# have DDL rights; it only needs to read and write them.
REQUIRED_TABLES: dict[str, TableRequirement] = {
    "conversations": TableRequirement(
        columns=("id", "user_id", "company_id", "title", "created_at", "updated_at", "deleted_at"),
        privileges=("SELECT", "INSERT", "UPDATE"),
    ),
    "turns": TableRequirement(
        columns=(
            "id",
            "conversation_id",
            "run_id",
            "user_id",
            "permission",
            "question",
            "answer",
            "outcome",
            "error",
            "tools_used",
            "model_calls",
            "input_tokens",
            "output_tokens",
            "duration_ms",
            "worker_pid",
            "created_at",
            "charts",
        ),  # fmt: skip
        privileges=("SELECT", "INSERT"),
    ),
}


@dataclass(frozen=True)
class TableState:
    """What the database reports for one table, as seen by the current role."""

    columns: frozenset[str]
    privileges: frozenset[str]
    # USAGE on the sequence behind `id`; None when `id` is not sequence-backed.
    sequence_usage: bool | None = None


class SchemaError(RuntimeError):
    """The conversation tables are missing, incomplete, or not writable by the app role."""


def schema_problems(
    schema_usage: bool | None, tables: Mapping[str, TableState | None]
) -> list[str]:
    """Human-readable problems, empty when the store can work. `schema_usage` is None when the
    schema does not exist; a table maps to None when it does not exist or is not visible."""
    if schema_usage is None:
        return [f"schema {SCHEMA!r} does not exist"]
    if not schema_usage:
        return [f"role has no USAGE on schema {SCHEMA!r}"]

    problems: list[str] = []
    for name, requirement in REQUIRED_TABLES.items():
        table = f"{SCHEMA}.{name}"
        state = tables.get(name)
        if state is None:
            problems.append(f"table {table} does not exist or is not visible to the role")
            continue
        missing_columns = [c for c in requirement.columns if c not in state.columns]
        if missing_columns:
            problems.append(f"table {table} is missing columns: {', '.join(missing_columns)}")
        missing_privileges = [p for p in requirement.privileges if p not in state.privileges]
        if missing_privileges:
            problems.append(f"role lacks {', '.join(missing_privileges)} on {table}")
        if "INSERT" in requirement.privileges and state.sequence_usage is False:
            problems.append(f"role lacks USAGE on the id sequence of {table}")
    return problems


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

    async def verify_schema(self) -> None:
        """Raise SchemaError unless every table, column and privilege the store relies on is
        there. Read-only: inspects the catalog, never runs DDL."""
        async with self.pool.acquire() as conn:
            schema_usage: bool | None = await conn.fetchval(
                "SELECT has_schema_privilege(oid, 'USAGE') FROM pg_namespace WHERE nspname = $1",
                SCHEMA,
            )
            tables: dict[str, TableState | None] = {}
            if schema_usage:
                for name, requirement in REQUIRED_TABLES.items():
                    tables[name] = await _table_state(conn, name, requirement)
        problems = schema_problems(schema_usage, tables)
        if problems:
            raise SchemaError(
                "Conversation tables are not usable: "
                + "; ".join(problems)
                + ". Create or grant them as a privileged role (see src/workhub_agent/migrations/)."
            )

    async def create(self, user: UserClaims, title: str | None = None) -> Conversation:
        row = await self.pool.fetchrow(
            "INSERT INTO agent.conversations(user_id, company_id, title) VALUES ($1, $2, $3) "
            "RETURNING id, title, created_at, updated_at",
            user.user_id,
            user.company_id,
            title,
        )
        return Conversation.model_validate(dict(row))

    async def list_for(self, user_id: int, *, limit: int) -> list[Conversation]:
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

    async def turns(self, conversation_id: UUID, *, limit: int) -> list[Turn]:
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


async def _table_state(
    conn: asyncpg.Connection | asyncpg.pool.PoolConnectionProxy,
    name: str,
    requirement: TableRequirement,
) -> TableState | None:
    rows = await conn.fetch(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = $1 AND table_name = $2",
        SCHEMA,
        name,
    )
    if not rows:
        return None
    table = f"{SCHEMA}.{name}"
    granted = await conn.fetch(
        "SELECT p FROM unnest($2::text[]) AS p WHERE has_table_privilege($1, p)",
        table,
        list(requirement.privileges),
    )
    sequence = await conn.fetchval("SELECT pg_get_serial_sequence($1, 'id')", table)
    sequence_usage = (
        None
        if sequence is None
        else await conn.fetchval("SELECT has_sequence_privilege($1, 'USAGE')", sequence)
    )
    return TableState(
        columns=frozenset(row["column_name"] for row in rows),
        privileges=frozenset(row["p"] for row in granted),
        sequence_usage=sequence_usage,
    )
