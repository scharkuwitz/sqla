import pytest
import sqlglot
from sqlglot import exp

from workhub_agent.data.sql_guard import QueryRejected, prepare_query

PREDICATE = "created_user_id = 7"
FILTERS = {"request": PREDICATE}


def _same_tree(a: str, b: str) -> bool:
    return sqlglot.parse_one(a, read="postgres") == sqlglot.parse_one(b, read="postgres")


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("SELECT id, title FROM request LIMIT 5", id="plain-select"),
        pytest.param(
            "WITH pr AS (SELECT status_id, count(*) AS n FROM request GROUP BY status_id) "
            "SELECT pr.*, s.name FROM pr LEFT JOIN workflow_status s ON s.id = pr.status_id",
            id="cte-and-join",
        ),
        pytest.param(
            "SELECT id FROM request UNION ALL SELECT id FROM purchase_order", id="union-all"
        ),
        pytest.param("SELECT * FROM public.request", id="explicit-public-schema"),
        pytest.param("SELECT * FROM PUBLIC.request", id="public-schema-any-case"),
    ],
)
def test_read_queries_are_accepted(sql: str) -> None:
    assert _same_tree(prepare_query(sql, {}), sql)


def test_trailing_semicolon_and_whitespace_are_stripped() -> None:
    assert prepare_query("  SELECT 1;  ", {}) == "SELECT 1"


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        pytest.param("DELETE FROM request", "Only SELECT", id="delete"),
        pytest.param("INSERT INTO request (id) VALUES (1)", "Only SELECT", id="insert"),
        pytest.param("UPDATE request SET is_done = true", "Only SELECT", id="update"),
        pytest.param("DROP TABLE request", "Only SELECT", id="drop"),
        pytest.param("VALUES (1)", "Only SELECT", id="bare-values"),
        pytest.param(
            "WITH gone AS (DELETE FROM request RETURNING *) SELECT * FROM gone",
            "WITH block",
            id="write-inside-cte",
        ),
        pytest.param("SELECT 1; DROP TABLE request", "exactly one", id="two-statements"),
        pytest.param("SELECT 1; SELECT 2", "exactly one", id="two-selects"),
        pytest.param("", "exactly one", id="empty"),
        pytest.param("SELECT * FROM pg_catalog.pg_user", "non-public", id="pg-catalog"),
        pytest.param("SELECT * FROM agent.turns", "non-public", id="agent-schema"),
        pytest.param("SELEC 1 FRM", "Could not parse", id="unparseable"),
        pytest.param("SELECT (1", "Could not parse", id="unbalanced-parenthesis"),
        pytest.param("SELECT 'abc FROM request", "Could not parse", id="unclosed-string"),
        pytest.param('SELECT "id FROM request', "Could not parse", id="unclosed-identifier"),
    ],
)
@pytest.mark.parametrize("filters", [{}, FILTERS], ids=["unfiltered", "filtered"])
def test_non_read_queries_are_rejected(sql: str, reason: str, filters: dict[str, str]) -> None:
    # Rejection must not depend on whether the user has row filters.
    with pytest.raises(QueryRejected, match=reason):
        prepare_query(sql, filters)


def _filtered_tables(tree: exp.Expr, name: str) -> list[exp.Table]:
    return [t for t in tree.find_all(exp.Table) if t.name.lower() == name]


def _assert_every_reference_is_scoped(sql: str, table: str, predicate: str) -> None:
    """Each remaining reference to `table` must be the inner FROM of a `WHERE predicate` subquery."""
    tree = sqlglot.parse_one(sql, read="postgres")
    refs = _filtered_tables(tree, table)
    assert refs, f"no reference to {table} left in: {sql}"
    expected_where = sqlglot.parse_one(predicate, read="postgres")
    for ref in refs:
        select = ref.find_ancestor(exp.Select)
        assert select is not None
        assert isinstance(select.parent, exp.Subquery), (
            f"{table} is not wrapped in a subquery: {sql}"
        )
        where = select.args.get("where")
        assert where is not None and where.this == expected_where, f"unscoped {table} in: {sql}"


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("SELECT id FROM request", id="no-alias"),
        pytest.param("SELECT r.id FROM request r", id="alias"),
        pytest.param("SELECT id FROM public.request", id="schema-qualified"),
        pytest.param("SELECT id FROM REQUEST", id="upper-case"),
        pytest.param(
            "SELECT a.id FROM request a JOIN request b ON a.parent_id = b.id",
            id="self-join",
        ),
        pytest.param("SELECT * FROM (SELECT id FROM request) s", id="subquery"),
        pytest.param(
            "SELECT id FROM purchase_order WHERE request_id IN (SELECT id FROM request)",
            id="subquery-in-where",
        ),
        pytest.param("WITH x AS (SELECT id FROM request) SELECT * FROM x", id="inside-cte"),
        pytest.param(
            "WITH request AS (SELECT id FROM request) SELECT * FROM request",
            id="cte-named-like-filtered-table",
        ),
        pytest.param(
            "SELECT id FROM request UNION ALL SELECT id FROM request",
            id="union",
        ),
    ],
)
def test_every_reference_to_a_filtered_table_is_scoped(sql: str) -> None:
    rewritten = prepare_query(sql, FILTERS)
    _assert_every_reference_is_scoped(rewritten, "request", PREDICATE)
    # The rewrite must still be a valid read query.
    prepare_query(rewritten, {})


def test_each_filtered_reference_gets_the_predicate_exactly_once() -> None:
    sql = "SELECT a.id FROM request a JOIN request b ON a.parent_id = b.id"
    tree = sqlglot.parse_one(prepare_query(sql, FILTERS), read="postgres")
    # Two references, each wrapped once: no subquery nested inside another.
    assert len(list(tree.find_all(exp.Subquery))) == 2
    assert len(list(tree.find_all(exp.Where))) == 2


@pytest.mark.parametrize(
    ("sql", "alias"),
    [
        ("SELECT r.id FROM request r", "r"),
        ("SELECT request.id FROM request", "request"),
    ],
)
def test_rewrite_keeps_the_name_outer_columns_refer_to(sql: str, alias: str) -> None:
    tree = sqlglot.parse_one(prepare_query(sql, FILTERS), read="postgres")
    subquery = tree.find(exp.Subquery)
    assert subquery is not None
    assert subquery.alias == alias


def test_unfiltered_tables_are_left_alone() -> None:
    sql = "SELECT p.id FROM purchase_order p"
    assert _same_tree(prepare_query(sql, FILTERS), sql)


def test_no_filters_is_a_no_op() -> None:
    sql = "SELECT r.id FROM request r"
    assert _same_tree(prepare_query(sql, {}), sql)
