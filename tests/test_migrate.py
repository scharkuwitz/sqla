"""Migration discovery tests, plus integration tests (migrations and the store's startup schema
check) against a throwaway Postgres.

The integration tests DROP the `agent` schema. They run only when TEST_DATABASE_URL is set and
its database name contains "test", e.g.:

    docker run -d --rm --name pg-test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=workhub_test \
        -p 55432:5432 postgres:17
    TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/workhub_test uv run pytest
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest

from workhub_agent.migrate import (
    MigrationError,
    applied_versions,
    discover,
    migrate,
    pending,
)
from workhub_agent.store.conversations import ConversationStore, SchemaError

# --- discovery ---------------------------------------------------------------------------


def test_packaged_migrations_are_contiguous() -> None:
    migrations = discover()
    assert [m.version for m in migrations] == list(range(1, len(migrations) + 1))
    assert migrations[0].label == "0001_conversations_and_turns"


def _write(directory: Path, *names: str) -> Path:
    for name in names:
        (directory / name).write_text("SELECT 1;", encoding="utf-8")
    return directory


@pytest.mark.parametrize(
    "names",
    [
        pytest.param(["0001_a.sql", "0003_c.sql"], id="gap"),
        pytest.param(["0001_a.sql", "0001_b.sql"], id="duplicate-version"),
        pytest.param(["0002_b.sql"], id="does-not-start-at-1"),
        pytest.param(["1_a.sql"], id="unpadded-version"),
        pytest.param(["0001_Has-Dash.sql"], id="bad-name"),
    ],
)
def test_malformed_migration_sets_are_rejected(tmp_path: Path, names: list[str]) -> None:
    with pytest.raises(MigrationError):
        discover(_write(tmp_path, *names))


def test_discovery_orders_by_version(tmp_path: Path) -> None:
    labels = [m.label for m in discover(_write(tmp_path, "0002_b.sql", "0001_a.sql"))]
    assert labels == ["0001_a", "0002_b"]


# --- integration ---------------------------------------------------------------------------

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

# The DDL that ConversationStore.ensure_schema ran at startup before versioned migrations.
LEGACY_SCHEMA_SQL = """
CREATE SCHEMA agent;
CREATE TABLE agent.conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id bigint NOT NULL,
    company_id bigint NOT NULL, title text, created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(), deleted_at timestamptz
);
CREATE INDEX conversations_by_user
    ON agent.conversations (user_id, updated_at DESC) WHERE deleted_at is NULL;
CREATE TABLE agent.turns (
    id bigserial PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES agent.conversations(id),
    run_id text NOT NULL UNIQUE, user_id bigint NOT NULL, permission smallint NOT NULL,
    question text NOT NULL, answer text,
    outcome text NOT NULL CHECK (outcome in ('completed', 'failed', 'cancelled')),
    error text, tools_used text[] NOT NULL DEFAULT '{}', model_calls int NOT NULL,
    input_tokens int NOT NULL, output_tokens int NOT NULL, duration_ms int NOT NULL,
    worker_pid int NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX turns_by_conversation ON agent.turns (conversation_id, id);
ALTER TABLE agent.turns ADD COLUMN IF NOT EXISTS charts jsonb NOT NULL DEFAULT '[]';
"""

needs_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def conn() -> AsyncIterator[asyncpg.Connection]:
    assert TEST_DATABASE_URL
    connection = await asyncpg.connect(TEST_DATABASE_URL)
    try:
        database = await connection.fetchval("SELECT current_database()")
        if "test" not in database:
            pytest.fail(f"Refusing to drop the agent schema in non-test database {database!r}")
        await connection.execute("DROP SCHEMA IF EXISTS agent CASCADE")
        yield connection
    finally:
        await connection.close()


async def _columns(conn: asyncpg.Connection, table: str) -> list[str]:
    rows = await conn.fetch(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'agent' AND table_name = $1 ORDER BY ordinal_position",
        table,
    )
    return [row["column_name"] for row in rows]


@needs_db
@pytest.mark.anyio
async def test_fresh_database_is_migrated_from_scratch(conn: asyncpg.Connection) -> None:
    migrations = discover()
    assert await applied_versions(conn) == set()

    applied = await migrate(conn, migrations)

    assert [m.version for m in applied] == [m.version for m in migrations]
    assert await pending(conn, migrations) == []
    assert "charts" in await _columns(conn, "turns")
    assert await migrate(conn, migrations) == []  # second run is a no-op


@needs_db
@pytest.mark.anyio
async def test_legacy_database_adopts_migrations_without_changes(conn: asyncpg.Connection) -> None:
    await conn.execute(LEGACY_SCHEMA_SQL)
    conversation = await conn.fetchval(
        "INSERT INTO agent.conversations (user_id, company_id) VALUES (1, 1) RETURNING id"
    )
    before = {t: await _columns(conn, t) for t in ("conversations", "turns")}

    await migrate(conn, discover())

    assert {t: await _columns(conn, t) for t in ("conversations", "turns")} == before
    assert await conn.fetchval("SELECT id FROM agent.conversations") == conversation


@needs_db
@pytest.mark.anyio
async def test_store_schema_check_fails_until_migrated(conn: asyncpg.Connection) -> None:
    """The migrations create everything ConversationStore.verify_schema requires."""
    assert TEST_DATABASE_URL
    pool = await asyncpg.create_pool(TEST_DATABASE_URL, min_size=1, max_size=1)
    try:
        store = ConversationStore(pool)
        with pytest.raises(SchemaError, match="schema 'agent' does not exist"):
            await store.verify_schema()
        await migrate(conn, discover())
        await store.verify_schema()
        await conn.execute("ALTER TABLE agent.turns DROP COLUMN charts")
        with pytest.raises(SchemaError, match="agent.turns is missing columns: charts"):
            await store.verify_schema()
    finally:
        await pool.close()
