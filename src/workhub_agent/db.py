import json
import asyncio
import asyncpg
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from workhub_agent.config import load_database_config
from workhub_agent.settings import Settings, get_settings
from workhub_agent.sql_guard import check_query


@asynccontextmanager
async def puul(settings: Settings) -> AsyncGenerator[asyncpg.Pool, None]:

    pool = await asyncpg.create_pool(
        dsn=settings.database_url.get_secret_value(),
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
        server_settings={
            "application_name": "workhub-agent",
            "default_transaction_read_only": "on",
        },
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

    def to_json(self) -> str:
        payload = {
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


async def read(pool: asyncpg.Pool, sql: str, *, max_rows: int, timeout_ms: int) -> QueryResult:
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


async def _test(safe_query: str, hazard_query: str) -> None:
    settings = get_settings()
    async with puul(settings=settings) as pool:
        result = await read(
            pool=pool,
            sql=check_query(safe_query),
            max_rows=settings.max_results_rows,
            timeout_ms=settings.statement_timeout_ms
        )

        print(result.to_json())

        try:
            await read(pool, hazard_query, max_rows=5, timeout_ms=settings.statement_timeout_ms)
        except asyncpg.PostgresError as error:
            print(f"PostgreSQL refused: {type(error).__name__}\nErroneous query:\t{hazard_qry}")
        except Exception as error:
            print(f"Unknown exception: {error}")

if __name__ == "__main__":
    safe_qry = """
    WITH x AS (SELECT status_id, count(*) cnt FROM request
    WHERE related_table='purchase_request'
    GROUP BY status_id)
        SELECT x.*, s.name state FROM x
        LEFT JOIN workflow_status s
        ON s.id = x.status_id
    """

    hazard_qry = """
    WITH x AS (DELETE FROM workflow_status_type RETURNING *)
    SELECT * FROM x;
    """
    asyncio.run(_test(safe_qry, hazard_qry))
