import asyncpg
from agents import RunContextWrapper, Tool, function_tool

from workhub_agent.charts import ChartRejected, ChartType, SavedResult, build_chart
from workhub_agent.db import fetch, get_table_metadata
from workhub_agent.deps import AgentDeps
from workhub_agent.schema import render_table
from workhub_agent.sql_guard import QueryRejected, apply_row_filters, check_query


@function_tool
async def run_query(ctx: RunContextWrapper[AgentDeps], sql: str, purpose: str) -> str:
    """This tool runs ONE read-only PostgreSQL query and returns
    the resulting rows as JSON. SELECT or WITH ... SELECT queries
    are fine along with other read-only operations such as union,
    join, aggregation.

    Each result is marked with a result_id (r1, r2, ...) that can
    be used by render_chart in the final response for diagrams and
    charts. Consider aggregates over analyzing raw rows because
    results are capped.

    Args:
        sql: A single PostgreSQL SELECT statement.
        purpose: One short phrase saying what this result shows, e.g. "Төлбөрийн хүсэлт, сараар, 2026 он"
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
            deps.pool,
            sql,
            max_rows=deps.settings.max_results_rows,
            timeout_ms=deps.settings.statement_timeout_ms,
        )

    except asyncpg.PostgresError as error:
        return f"PostgreSQL error ({type(error).__name__}): {error}"

    result_id = f"r{len(deps.results) + 1}"
    deps.results[result_id] = SavedResult(purpose=purpose, result=result)
    return result.to_json(result_id=result_id)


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


def _available(deps: AgentDeps) -> str:
    if not deps.results:
        return "none yet - run a query first"
    return "; ".join(
        f"{rid} ({saved.purpose}, columns {saved.result.columns})"
        for rid, saved in deps.results.items()
    )


@function_tool
async def render_chart(
    ctx: RunContextWrapper[AgentDeps],
    result_id: str,
    chart_type: ChartType,
    x: str,
    y: list[str],
    title: str,
    series: str | None = None,
    y_title: str = "",
) -> str:
    """Shows the user a chart built from a 'run_query' tool response.

    The result must already have the chart's shape: one row per x value
    or x value and group, aggregated and ordered by x. If no result has
    that shape, run a new query for it first.

    Args:
        result_id: The result_id of the 'run_query' result to plot, e.g. "r2".
        chart_type: line for trends over time, bar for comparing categories, pie for shares of one whole
        x: Column for the x axis (or the pie slice labels)
        y: Numeric column(s) to plot. With series (long format), exactly one.
        title: Short chart title, to be displayed for user.
        series: Optional group column for long-format results; each group becomes its own line or bar set.
        y_title: Optional unit or meaning of the y axis e.g. "requests" or "MNT, millions".
    """
    deps = ctx.context
    saved = deps.results.get(result_id)
    if saved is None:
        return f"Unknown result_id '{result_id}'. Results in this answer run so far: {_available(deps)}"
    if len(deps.charts) >= deps.settings.max_charts_per_answer:
        return f"Chart limit reached ({deps.settings.max_charts_per_answer}) per answer. Use the charts you have."
    try:
        chart = build_chart(
            chart_id=f"Chart_{len(deps.charts) + 1}",
            result_id=result_id,
            saved=saved,
            kind=chart_type,
            x=x,
            y=y,
            series=series,
            title=title,
            y_title=y_title,
            max_points=deps.settings.max_chart_points,
        )
    except ChartRejected as e:
        return f"Chart not created: {e}"

    deps.charts.append(chart)
    plotted = ", ".join(d.label for d in chart.datasets)
    return (
        f"{chart.id} created: {chart.type} chart of {plotted} by {x}, {len(chart.labels)} points."
        f"from {result_id} ('{saved.purpose}'). If that is not the data you meant, make the right"
        f"chart instead. Put [[chart:{chart.id}]] on its own line where the chart belongs."
    )


ALL_TOOLS: list[Tool] = [run_query, describe_table, render_chart]
