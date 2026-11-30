"""Versioned SQL migrations for the `agent` schema.

Migrations are `migrations/NNNN_<name>.sql` files, applied in version order, each in its own
transaction, and recorded in `agent.schema_migrations`. Run once per deploy:

    python -m workhub_agent.migrate          # apply pending migrations
    python -m workhub_agent.migrate --check  # exit 1 if any are pending

The app only checks at startup that every known migration has been applied (`check_schema`);
it never runs DDL itself.
"""

import argparse
import asyncio
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import asyncpg
from asyncpg.pool import PoolConnectionProxy

logger = logging.getLogger("workhub.migrate")

# A plain connection or one acquired from a pool.
Connection = asyncpg.Connection | PoolConnectionProxy

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
FILENAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
# Same key the pre-migration ensure_schema used, so old and new code never run DDL concurrently.
LOCK_KEY = "workhub_agent.schema"

BOOTSTRAP_SQL = """
CREATE SCHEMA IF NOT EXISTS agent;
CREATE TABLE IF NOT EXISTS agent.schema_migrations (
    version     integer PRIMARY KEY,
    name        text NOT NULL,
    applied_at  timestamptz NOT NULL DEFAULT now()
);
"""


class MigrationError(RuntimeError):
    """Migration files are malformed, or the database is missing migrations."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path

    @property
    def label(self) -> str:
        return f"{self.version:04d}_{self.name}"

    def sql(self) -> str:
        return self.path.read_text(encoding="utf-8")


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Migration files in version order. Versions must be unique and contiguous from 1."""
    migrations: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):
        match = FILENAME.match(path.name)
        if match is None:
            raise MigrationError(f"Bad migration file name {path.name!r}: expected NNNN_name.sql")
        migrations.append(Migration(int(match[1]), match[2], path))

    versions = [m.version for m in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise MigrationError(f"Migration versions must be 1..N without gaps or repeats: {versions}")
    return migrations


async def applied_versions(conn: Connection) -> set[int]:
    if not await conn.fetchval("SELECT to_regclass('agent.schema_migrations') IS NOT NULL"):
        return set()
    rows = await conn.fetch("SELECT version FROM agent.schema_migrations")
    return {row["version"] for row in rows}


async def pending(conn: Connection, migrations: list[Migration]) -> list[Migration]:
    done = await applied_versions(conn)
    return [m for m in migrations if m.version not in done]


async def migrate(conn: Connection, migrations: list[Migration]) -> list[Migration]:
    """Apply pending migrations. Safe to run concurrently: a session advisory lock serializes runs."""
    await conn.execute("SELECT pg_advisory_lock(hashtext($1))", LOCK_KEY)
    try:
        await conn.execute(BOOTSTRAP_SQL)
        todo = await pending(conn, migrations)
        for migration in todo:
            async with conn.transaction():
                await conn.execute(migration.sql())
                await conn.execute(
                    "INSERT INTO agent.schema_migrations (version, name) VALUES ($1, $2)",
                    migration.version,
                    migration.name,
                )
            logger.info("Applied migration %s", migration.label)
        return todo
    finally:
        await conn.execute("SELECT pg_advisory_unlock(hashtext($1))", LOCK_KEY)


async def check_schema(pool: asyncpg.Pool, migrations: list[Migration] | None = None) -> None:
    """Raise MigrationError unless every known migration has been applied."""
    migrations = discover() if migrations is None else migrations
    async with pool.acquire() as conn:
        missing = await pending(conn, migrations)
    if missing:
        raise MigrationError(
            "Database schema is out of date; missing migrations: "
            + ", ".join(m.label for m in missing)
            + ". Run `python -m workhub_agent.migrate` first."
        )


async def _main(check_only: bool) -> int:
    from workhub_agent.settings import get_settings

    migrations = discover()
    conn = await asyncpg.connect(get_settings().database_url.get_secret_value())
    try:
        if check_only:
            todo = await pending(conn, migrations)
            for migration in todo:
                print(f"pending: {migration.label}")
            print("up to date" if not todo else f"{len(todo)} pending")
            return 1 if todo else 0
        applied = await migrate(conn, migrations)
        print(f"applied {len(applied)} migration(s); schema at version {len(migrations)}")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(
        description="Apply versioned SQL migrations to the agent schema."
    )
    parser.add_argument("--check", action="store_true", help="only report pending migrations")
    sys.exit(asyncio.run(_main(parser.parse_args().check)))
