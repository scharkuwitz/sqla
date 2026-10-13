import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from workhub_agent.auth import UserClaims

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
        scoped = sqlglot.parse_one(f"SELECT * FROM {name} WHERE {filters[name]}", read="postgres")
        table.replace(scoped.subquery(table.alias_or_name))

    return tree.sql(dialect="postgres")


# if __name__ == "__main__":
#     cases = {
#         "plain select":     "select id, amount from request limit 5;",
#         "cte + join":       "with pr as (select status_id, count(*) as n from request where related_table='purchase_request' group by status_id) select pr.*, s.name status_name from pr left join workflow_status s on pr.status_id=s.id;",
#         "union":            "select id from request union all select id from purchase_order",
#         "delete":           "delete from request",
#         "two statements":   "select 1; drop table requests",
#         "write in cte":     "with gone as (delete from requests returning *) select * from gone",
#         "row lock":         "select * from request for update"
#     }

#     for label, sql in cases.items():
#         try:
#             check_query(sql)
#             print(f"✔️ ТЭНЦСЭН: {label}\n\t➜ {sql.upper()}")
#         except QueryRejected as error:
#             print(f"❌ УНАСАН: {label}\n\t➜ {sql.upper()}")
#             print(f"ШАЛТГААН: {error}")

if __name__ == "__main__":
    levels = {
        "employee": {"request": "created_user_id = 1021"},
        "head": {"request": "company_id = 7"},
    }
    sql = "SELECT r.id, pr.item_name FROM request r JOIN purchase_request pr ON pr.request_id = r.id"
    for level, filters in levels.items():
        print(f"{level:9}-> {apply_row_filters(check_query(sql), filters)}")
    print(f"{'master':9}-> {check_query(sql)}")