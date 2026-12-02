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
from urllib.parse import urlparse

import asyncpg
import pytest

from workhub_agent.auth import UserClaims
from workhub_agent.data.db import _init_connection  # pyright: ignore[reportPrivateUsage]
from workhub_agent.migrate import (
    MigrationError,
    applied_versions,
    discover,
    migrate,
    pending,
)
from workhub_agent.store.conversations import (
    ConversationStore,
    SchemaError,
    TurnRecord,
)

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


# --- the store's startup check against a restricted app role ------------------------------

APP_ROLE = "agent_app_test"
APP_PASSWORD = "app-test-pw"

# What the store's statements need; deliberately narrower than "all privileges", with UPDATE
# limited to the columns the store sets.
APP_GRANTS = """
GRANT USAGE ON SCHEMA agent TO agent_app_test;
GRANT SELECT, INSERT ON agent.conversations, agent.turns TO agent_app_test;
GRANT UPDATE (title, updated_at, deleted_at) ON agent.conversations TO agent_app_test;
GRANT USAGE ON SEQUENCE agent.turns_id_seq TO agent_app_test;
"""


@pytest.fixture
async def app_store(conn: asyncpg.Connection) -> AsyncIterator[ConversationStore]:
    """A migrated schema, accessed as a role with only the grants in APP_GRANTS. Tests change
    the schema or grants through `conn` (the owner) and call `verify_schema` again."""
    assert TEST_DATABASE_URL
    await conn.execute(f"DROP ROLE IF EXISTS {APP_ROLE}")
    await conn.execute(f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}'")
    await migrate(conn, discover())
    await conn.execute(APP_GRANTS)
    url = urlparse(TEST_DATABASE_URL)
    pool = await asyncpg.create_pool(
        host=url.hostname,
        port=url.port,
        database=url.path.lstrip("/"),
        user=APP_ROLE,
        password=APP_PASSWORD,
        min_size=1,
        max_size=1,
        init=_init_connection,  # the app's jsonb codec
    )
    try:
        yield ConversationStore(pool)
    finally:
        await pool.close()
        await conn.execute("DROP SCHEMA IF EXISTS agent CASCADE")
        await conn.execute(f"DROP ROLE IF EXISTS {APP_ROLE}")


async def _store_works(store: ConversationStore) -> None:
    """Run every statement the store issues, to confirm the check agrees with reality."""
    user = UserClaims(user_id=1, company_id=1, permission=1)
    conversation = await store.create(user, "hello")
    await store.save_turn(
        conversation.id,
        TurnRecord(
            run_id="run-1",
            user_id=1,
            permission=1,
            question="q",
            answer="a",
            outcome="completed",
            tools_used=[],
            model_calls=1,
            input_tokens=1,
            output_tokens=1,
            duration_ms=1,
            worker_pid=1,
        ),
    )
    assert await store.is_owner(conversation.id, 1)
    assert len(await store.turns(conversation.id, limit=10)) == 1
    assert len(await store.history(conversation.id, 10)) == 1
    assert len(await store.list_for(1, limit=10)) == 1
    await store.soft_delete(conversation.id)


@needs_db
@pytest.mark.anyio
async def test_minimal_grants_pass_and_the_store_works(app_store: ConversationStore) -> None:
    """Column-level UPDATE and no table-level UPDATE/DELETE: enough for the real statements."""
    await app_store.verify_schema()
    await _store_works(app_store)


@needs_db
@pytest.mark.anyio
async def test_sequence_update_grant_is_enough(
    conn: asyncpg.Connection, app_store: ConversationStore
) -> None:
    """nextval() accepts UPDATE on the sequence as well as USAGE."""
    await conn.execute(f"REVOKE USAGE ON SEQUENCE agent.turns_id_seq FROM {APP_ROLE}")
    await conn.execute(f"GRANT UPDATE ON SEQUENCE agent.turns_id_seq TO {APP_ROLE}")
    await app_store.verify_schema()
    await _store_works(app_store)


@needs_db
@pytest.mark.anyio
async def test_missing_sequence_grant_is_reported(
    conn: asyncpg.Connection, app_store: ConversationStore
) -> None:
    await conn.execute(f"REVOKE ALL ON SEQUENCE agent.turns_id_seq FROM {APP_ROLE}")
    with pytest.raises(SchemaError, match=r"cannot use the sequence that generates agent.turns.id"):
        await app_store.verify_schema()


@needs_db
@pytest.mark.anyio
async def test_identity_column_needs_no_sequence_grant(
    conn: asyncpg.Connection, app_store: ConversationStore
) -> None:
    await conn.execute(
        "ALTER TABLE agent.turns ALTER COLUMN id DROP DEFAULT;"
        "ALTER TABLE agent.turns ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY"
    )
    await conn.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA agent FROM {APP_ROLE}")
    await app_store.verify_schema()
    await _store_works(app_store)


@needs_db
@pytest.mark.anyio
async def test_id_without_default_is_reported(
    conn: asyncpg.Connection, app_store: ConversationStore
) -> None:
    await conn.execute("ALTER TABLE agent.turns ALTER COLUMN id DROP DEFAULT")
    with pytest.raises(SchemaError, match=r"agent.turns.id is NOT NULL without a default"):
        await app_store.verify_schema()


@needs_db
@pytest.mark.anyio
async def test_conversation_id_without_default_is_reported(
    conn: asyncpg.Connection, app_store: ConversationStore
) -> None:
    await conn.execute("ALTER TABLE agent.conversations ALTER COLUMN id DROP DEFAULT")
    with pytest.raises(SchemaError, match=r"agent.conversations.id is NOT NULL without a default"):
        await app_store.verify_schema()


@needs_db
@pytest.mark.anyio
async def test_table_without_id_column_raises_schema_error(
    conn: asyncpg.Connection, app_store: ConversationStore
) -> None:
    await conn.execute("ALTER TABLE agent.turns DROP CONSTRAINT turns_pkey")
    await conn.execute("ALTER TABLE agent.turns DROP COLUMN id")
    with pytest.raises(SchemaError, match=r"agent.turns is missing columns: id"):
        await app_store.verify_schema()


@needs_db
@pytest.mark.anyio
async def test_missing_column_privilege_is_reported(
    conn: asyncpg.Connection, app_store: ConversationStore
) -> None:
    await conn.execute(f"REVOKE UPDATE (deleted_at) ON agent.conversations FROM {APP_ROLE}")
    with pytest.raises(
        SchemaError, match=r"role lacks UPDATE on agent.conversations\(deleted_at\)"
    ):
        await app_store.verify_schema()
