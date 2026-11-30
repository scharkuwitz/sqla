from pathlib import Path
from typing import Literal

import pytest

from workhub_agent.auth import UserClaims
from workhub_agent.data.config import DatabaseConfig, TableSemantics, load_database_config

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
