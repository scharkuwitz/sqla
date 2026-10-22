import json
import asyncio
import asyncpg
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from workhub_agent.settings import Settings, get_settings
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
    

async def test(safe_query: str, hazard_query: str | None) -> None:
    settings = get_settings()
    async with open_pool(settings=settings) as pool:
        result = await fetch(
            pool=pool,
            sql=check_query(safe_query),
            max_rows=settings.max_results_rows,
            timeout_ms=settings.statement_timeout_ms
        )

        print(result.to_json())

        try:
            await fetch(pool, hazard_query, max_rows=5, timeout_ms=settings.statement_timeout_ms)
        except asyncpg.PostgresError as error:
            print(f"Зөвшөөрөхгүй үйлдэл: {type(error).__name__}\nQuery-г зөвшөөрөхгүй:\t{hazard_query}")
        except Exception as error:
            print(f"Алдаа: {error}")

async def _f(tables: list[str]) -> None:
    settings = get_settings()
    async with open_pool(settings) as pool:
        _ = await get_table_metadata(pool, tables)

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
    asyncio.run(test(safe_qry, hazard_qry))

    # tables = [
    #     "department",
    # ]

    # asyncio.run(_f(tables))
