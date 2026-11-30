from collections.abc import Callable
from typing import Literal, cast

import asyncpg
import pytest

from workhub_agent.agent.context import AgentDeps
from workhub_agent.auth import UserClaims
from workhub_agent.data.config import DatabaseConfig
from workhub_agent.settings import Settings

ROW_FILTERS = {
    1: {"request": "created_user_id = {user_id}"},
    2: {"request": "company_id = {company_id}"},
}


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,  # pyright: ignore[reportCallIssue]
        openai_api_key="sk-test",
        database_url="postgresql://u:p@h/db",
        jwt_secret="x" * 32,
    )


@pytest.fixture
def make_deps(settings: Settings) -> Callable[..., AgentDeps]:
    """AgentDeps for a user at the given permission level. The pool is a placeholder: tests
    that reach the database must patch the function that uses it."""

    def make(permission: Literal[1, 2, 3] = 1) -> AgentDeps:
        return AgentDeps(
            pool=cast(asyncpg.Pool, object()),
            db_config=DatabaseConfig.model_validate({"row_filters": ROW_FILTERS}),
            settings=settings,
            user=UserClaims(user_id=7, company_id=20, permission=permission),
        )

    return make
