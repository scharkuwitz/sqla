from pathlib import Path
from typing import Literal

import pytest
import sqlglot
from sqlglot import exp

from workhub_agent.auth import UserClaims
from workhub_agent.data.config import DatabaseConfig, TableSemantics, load_database_config
from workhub_agent.data.sql_guard import prepare_query

REPO_CONFIG = Path(__file__).resolve().parent.parent / "config" / "database.yaml"

CONFIG = DatabaseConfig.model_validate(
    {
        "tables": {"request": {"description": "Requests", "columns": {"id": "Primary key"}}},
        "row_filters": {
            1: {"request": "created_user_id = {user_id}"},
            2: {"Request": "company_id = {company_id}"},
        },
    }
)


@pytest.mark.parametrize(
    ("permission", "expected"),
    [
        pytest.param(1, {"request": "created_user_id = 15"}, id="employee-own-records"),
        pytest.param(2, {"request": "company_id = 20"}, id="head-own-company"),
        pytest.param(3, {}, id="master-unfiltered"),
    ],
)
def test_filters_for_each_permission_level(
    permission: Literal[1, 2, 3], expected: dict[str, str]
) -> None:
    user = UserClaims(user_id=15, company_id=20, permission=permission)
    assert CONFIG.filters_for(user) == expected


def test_filter_table_names_are_lower_cased() -> None:
    user = UserClaims(user_id=1, company_id=2, permission=2)
    assert list(CONFIG.filters_for(user)) == ["request"]


def test_semantics_for_unknown_table_is_empty() -> None:
    assert CONFIG.semantics_for("request").columns == {"id": "Primary key"}
    assert CONFIG.semantics_for("not_documented") == TableSemantics()


def test_repository_config_loads() -> None:
    config = load_database_config(REPO_CONFIG)
    assert config.tables
    assert set(config.row_filters) == {1, 2}
    master = UserClaims(user_id=1, company_id=1, permission=3)
    assert config.filters_for(master) == {}


# --- the repository's database.yaml ----------------------------------------------------------

NOTES_BUDGET_CHARS = 15_000  # roughly 5k tokens of the prompt; raise it deliberately


def _notes_size(config: DatabaseConfig) -> int:
    return len(config.global_notes) + sum(
        len(t.description) + sum(len(note) for note in t.columns.values())
        for t in config.tables.values()
    )


def test_repository_notes_stay_within_the_prompt_budget() -> None:
    assert _notes_size(load_database_config(REPO_CONFIG)) <= NOTES_BUDGET_CHARS


def test_every_filtered_table_is_documented_and_both_levels_filter_the_same_tables() -> None:
    config = load_database_config(REPO_CONFIG)

    assert set(config.row_filters[1]) == set(config.row_filters[2])
    assert set(config.row_filters[1]) <= set(config.tables)


@pytest.mark.parametrize("permission", [1, 2])
def test_every_repository_filter_parses_and_is_applied_once(permission: Literal[1, 2]) -> None:
    config = load_database_config(REPO_CONFIG)
    filters = config.filters_for(UserClaims(user_id=7, company_id=20, permission=permission))

    for table, predicate in filters.items():
        tree = sqlglot.parse_one(prepare_query(f"SELECT count(*) AS n FROM {table} t", filters))
        subquery = tree.find(exp.Subquery)  # breadth first: the user's own reference
        assert subquery is not None
        # The user's own table reference is wrapped once. Tables referenced inside the
        # predicate are not wrapped again.
        assert subquery.alias == "t", table
        assert subquery.this.args["where"].this == sqlglot.parse_one(predicate, into=exp.Condition)


def test_documented_columns_exist_once_in_the_notes() -> None:
    config = load_database_config(REPO_CONFIG)

    for table, semantics in config.tables.items():
        hidden = {name.lower() for name in semantics.hidden_columns}
        assert not hidden & {name.lower() for name in semantics.columns}, table
