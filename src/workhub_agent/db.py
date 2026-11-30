import json
import asyncpg
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from workhub_agent.settings import Settings
from workhub_agent.sql_guard import check_query

async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec(
        "jsonb", schema="pg_catalog",
        encoder=lambda value: json.dumps(value, ensure_ascii=False),
        decoder=json.loads,
    )

@asynccontextmanager
async def open_pool(settings: Settings) -> AsyncGenerator[asyncpg.Pool, None]:

    pool = await asyncpg.create_pool(
        dsn=settings.database_url.get_secret_value(),
        min_size=1,
        max_size=settings.db_pool_max_size,
        server_settings={"application_name": "workhub-agent"},
        command_timeout=30,
        init=_init_connection,
    )
    try:
        yield pool
    finally:
        await pool.close()


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool

    def to_json(self, result_id: str | None = None) -> str:
        payload: dict[str, Any] = {"result_id": result_id} if result_id else {}
        payload |= {
            "columns": self.columns,
            "rows": self.rows,
            "row_count": len(self.rows),
            "truncated": self.truncated
        }

        if self.truncated:
            payload["hint"] = (
                "Results truncated."
                "Process data efficiently."
                "Use filter or grouping."
            )
            
        return json.dumps(
                payload, 
                default=str,
                ensure_ascii=False
            )


async def fetch(pool: asyncpg.Pool, sql: str, *, max_rows: int, timeout_ms: int) -> QueryResult:

    # print(f"Query шалгаж байна")
    # print(f"\t{sql}")
    _ = check_query(sql)
    # print(f"Шалгалт давсан.")
    
    async with pool.acquire() as conn:
        async with conn.transaction(readonly=True):
            await conn.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
            statement = await conn.prepare(sql)
            columns = [attribute.name for attribute in statement.get_attributes()]
            cursor = await statement.cursor()
            records = await cursor.fetch(max_rows + 1)

    truncated = len(records) > max_rows
    rows = [list(r.values()) for r in records[:max_rows]]
    return QueryResult(
            columns=columns,
            rows=rows,
            truncated=truncated
        )


async def get_table_metadata(pool: asyncpg.Pool, tables: list[str]) -> dict[str, list[tuple[str, str]]]:
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT table_name, column_name, udt_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = ANY($1::text[])
            ORDER BY table_name, ordinal_position
            """,
            tables,
        )
    
    columns: dict[str, list[tuple[str, str]]] = {}
    for row in rows:
        columns.setdefault(row["table_name"], []).append((row["column_name"], row["udt_name"]))
    return columns
