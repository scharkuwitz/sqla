from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError
class QueryRejected(ValueError):
    """Raised when a model-written query is not allowed to run."""

_WRITE_NODES = (
    exp.Insert, exp.Update,
    exp.Delete, exp.Merge, exp.Into,
    exp.Lock, exp.Command
)

_FORBIDDEN_FUNCTIONS = {
    "pg_sleep", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "lo_import", "lo_export", "dblink", "dblink_exec", "set_config",
    "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf",
}

@dataclass(frozen=True)
class CheckedQuery:
    sql: str
    tables: frozenset[str]

def _function_name(func: exp.Func) -> str:
    name = func.name if isinstance(func, exp.Anonymous) else func.sql_name()
    return name.lower()


def check_query(sql: str, allowed_tables: set[str]) -> CheckedQuery:
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except ParseError as error:
        raise QueryRejected(f"Couldn't parse SQL: {error}") from error

    if len(statements) != 1:
        raise QueryRejected(f"Send exactly one SQL statement.")

    tree = statements[0]
    print(tree)
    print(type(tree))
    print(tree.name)
    print(tree.expressions)
    

if __name__ == "__main__":
    check_query("with x as (delete from requests where related_table='purchase_request' returning *) select * from x where id = 1", {})