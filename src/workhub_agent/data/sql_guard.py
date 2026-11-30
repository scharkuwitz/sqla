"""Validation and row scoping for model-written SQL.

`prepare_query` is the only entry point: it parses the SQL once, checks that it is a single
read query over the public schema, wraps every filtered table in a scoped subquery, and emits
the PostgreSQL that will actually run. Anything it cannot accept raises `QueryRejected`.
"""

from typing import cast

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError


class QueryRejected(ValueError):
    """Raised when a model-written query is not a read query."""


def _parse(sql: str) -> exp.Expr:
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except SqlglotError as error:  # ParseError, and TokenError for e.g. an unclosed quote
        raise QueryRejected(f"Could not parse SQL: {error}") from error

    if len(statements) != 1:
        raise QueryRejected("Send exactly one SQL statement!")
    return statements[0]


def _validate(tree: exp.Expr) -> None:
    if not isinstance(tree, exp.Query):
        raise QueryRejected(f"Only SELECT queries are allowed, got {tree.key.upper()}.")

    for cte in tree.find_all(exp.CTE):
        if not isinstance(cte.this, exp.Query):
            raise QueryRejected("Every WITH block must be a SELECT.")

    if any(t.db and t.db.lower() != "public" for t in tree.find_all(exp.Table)):
        raise QueryRejected("You cannot query non-public schema.")


def _apply_row_filters(tree: exp.Expr, filters: dict[str, str]) -> None:
    """Replace every reference to a filtered table with `(SELECT * FROM t WHERE p) AS alias`."""
    for table in list(tree.find_all(exp.Table)):
        name = table.name.lower()
        if name not in filters:
            continue
        # The predicates come from config/database.yaml, not from the model.
        scoped = cast(
            exp.Select,
            sqlglot.parse_one(f"SELECT * FROM {name} WHERE {filters[name]}", read="postgres"),
        )
        table.replace(scoped.subquery(table.alias_or_name))


def prepare_query(sql: str, filters: dict[str, str]) -> str:
    """Validate a model-written query and return the row-scoped PostgreSQL to execute.

    `filters` maps lower-case table names to the predicate that scopes them for this user
    (`DatabaseConfig.filters_for`); pass `{}` for an unrestricted user.
    """
    tree = _parse(sql)
    _validate(tree)
    _apply_row_filters(tree, filters)
    return tree.sql(dialect="postgres")
