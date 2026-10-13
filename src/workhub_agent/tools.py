import asyncpg
from agents import RunContextWrapper, function_tool

from workhub_agent.db import get_table_metadata, fetch
from workhub_agent.deps import AgentDeps
from workhub_agent.schema import render_table
from workhub_agent.sql_guard import QueryRejected, check_query, apply_row_filters

@function_tool
async def run_query(ctx: RunContextWrapper[AgentDeps], sql: str) -> str:
    """This tool runs ONE read-only PostgreSQL query and returns
    the resulting rows as JSON. SELECT or WITH ... SELECT queries 
    are fine along with other read-only operations such as union, 
    join, aggregation.

    Consider aggregates over analyzing raw rows because results
    are capped.

    Args:
        sql: A single PostgreSQL SELECT statement.
    """
    deps = ctx.context
    filters = deps.db_config.filters_for(deps.user)
    try:
        sql = apply_row_filters(sql, filters)
        sql = check_query(sql)
        filters = deps.db_config.filters_for(deps.user)
        if filters:
            sql = apply_row_filters(sql, filters)
    except QueryRejected as error:
        return f"Query rejected: {error} Fix the SQL and try again."
    
    try:
        result = await fetch(
            deps.pool, sql,
            max_rows=deps.settings.max_results_rows,
            timeout_ms=deps.settings.statement_timeout_ms,
        )

    except asyncpg.PostgresError as error:
        return f"PostgreSQL error ({type(error).__name__}): {error}"
    
    return result.to_json()

@function_tool
async def describe_table(ctx: RunContextWrapper[AgentDeps], table_name: str) -> str:
    """Look up the live columns of a table that is NOT documented in your instructions.

    Never call this for a documented table: its schema is already in your instructions.

    Args:
        table_name: Table name in the public schema.
    """
    deps = ctx.context
    table = table_name.strip().lower()
    live = await get_table_metadata(deps.pool, [table])
    if table not in live:
        return f"No table named '{table}' is visible to this database user." 

    return render_table(table, live[table], deps.db_config.semantics_for(table))


ALL_TOOLS = [run_query, describe_table]