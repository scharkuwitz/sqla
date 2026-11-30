"""run_query as the model sees it: through the SDK's tool invocation, with the database patched."""

import json
from collections.abc import Callable
from typing import Any

import pytest
import sqlglot
from agents.tool_context import ToolContext
from sqlglot import exp

from workhub_agent.agent import tools
from workhub_agent.agent.context import AgentDeps
from workhub_agent.agent.events import STATUS_ARG
from workhub_agent.models import QueryResult


async def _call_run_query(deps: AgentDeps, sql: str) -> str:
    arguments = json.dumps({"status": "Шалгаж байна", "sql": sql, "purpose": "test"})
    ctx = ToolContext(
        context=deps, tool_name="run_query", tool_call_id="call_1", tool_arguments=arguments
    )
    return str(await tools.run_query.on_invoke_tool(ctx, arguments))


@pytest.fixture
def executed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replaces db.fetch; collects the SQL that would have been executed."""
    statements: list[str] = []

    async def fake_fetch(pool: Any, sql: str, *, max_rows: int, timeout_ms: int) -> QueryResult:
        statements.append(sql)
        return QueryResult(columns=["n"], rows=[[1]], truncated=False)

    monkeypatch.setattr(tools, "fetch", fake_fetch)
    return statements


@pytest.mark.anyio
@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("SELEC id FRM request", id="parse-error"),
        pytest.param("SELECT 'abc FROM request", id="token-error"),
        pytest.param("DELETE FROM request", id="write"),
    ],
)
@pytest.mark.parametrize("permission", [1, 3], ids=["filtered-user", "master"])
async def test_rejected_sql_is_reported_to_the_model_and_never_executed(
    make_deps: Callable[..., AgentDeps], executed: list[str], sql: str, permission: int
) -> None:
    output = await _call_run_query(make_deps(permission), sql)

    assert output.startswith("Query rejected: "), output
    assert output.endswith("Fix the SQL and try again.")
    assert executed == []


@pytest.mark.anyio
async def test_filtered_user_query_runs_with_each_filter_once(
    make_deps: Callable[..., AgentDeps], executed: list[str]
) -> None:
    deps = make_deps(1)
    output = await _call_run_query(deps, "SELECT count(*) AS n FROM request r")

    assert json.loads(output)["result_id"] == "r1"
    assert "r1" in deps.results
    [sql] = executed
    tree = sqlglot.parse_one(sql, read="postgres")
    wheres = [w.this.sql() for w in tree.find_all(exp.Where)]
    assert wheres == ["created_user_id = 7"]


@pytest.mark.anyio
async def test_master_query_runs_unfiltered(
    make_deps: Callable[..., AgentDeps], executed: list[str]
) -> None:
    await _call_run_query(make_deps(3), "SELECT count(*) AS n FROM request r;")

    [sql] = executed
    assert sql == "SELECT COUNT(*) AS n FROM request AS r"


@pytest.mark.parametrize("tool", tools.ALL_TOOLS, ids=lambda tool: tool.name)
def test_every_tool_asks_the_model_for_a_status(tool: Any) -> None:
    """The live progress shown to users is the `status` argument of each tool call."""
    schema = tool.params_json_schema

    assert STATUS_ARG in schema["required"]
    assert schema["properties"][STATUS_ARG]["type"] == "string"
