from typing import cast

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError


class QueryRejected(ValueError):
    """Raised when a model-written query is not a read query."""


def check_query(sql: str) -> str:
    """Accepts a query and validates it."""

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except ParseError as error:
        raise QueryRejected(f"Could not parse SQL: {error}") from error

    if len(statements) != 1:
        raise QueryRejected("Send exactly one SQL statement!")

    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise QueryRejected(f"Only SELECT queries are allowed, got {tree.key.upper()}.")

    for cte in tree.find_all(exp.CTE):
        if not isinstance(cte.this, exp.Query):
            raise QueryRejected("Every WITH block must be a SELECT.")

    if any(t.db and t.db.lower() != "public" for t in tree.find_all(exp.Table)):
        raise QueryRejected("You cannot query non-public schema.")

    return sql.strip().rstrip(";")


def apply_row_filters(sql: str, filters: dict[str, str]) -> str:
    tree = sqlglot.parse_one(sql, read="postgres")
    for table in list(tree.find_all(exp.Table)):
        name = table.name.lower()
        if name not in filters:
            continue
        scoped = cast(
            exp.Select,
            sqlglot.parse_one(f"SELECT * FROM {name} WHERE {filters[name]}", read="postgres"),
        )
        table.replace(scoped.subquery(table.alias_or_name))

    return tree.sql(dialect="postgres")
