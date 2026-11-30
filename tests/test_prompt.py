"""The prompt template, its placeholders, and the per-run instruction built from it."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pytest
from agents import RunContextWrapper

from workhub_agent.agent import builder, prompt
from workhub_agent.agent.context import AgentDeps
from workhub_agent.agent.prompt import PromptError
from workhub_agent.auth import UserClaims
from workhub_agent.settings import Settings

REPO_PROMPT = Path(__file__).resolve().parent.parent / "config" / "prompt.md"
ALL_KEYS = {*prompt.STATIC_KEYS, *prompt.RUN_KEYS}


def _template(*, drop: frozenset[str] = frozenset(), extra: str = "") -> str:
    return " ".join("{{" + key + "}}" for key in sorted(ALL_KEYS - drop)) + extra


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "prompt.md"
    path.write_text(text, encoding="utf-8")
    return path


# --- template loading -------------------------------------------------------------------------


def test_repository_prompt_uses_every_placeholder_and_no_other() -> None:
    template = prompt.load_template(REPO_PROMPT)

    assert prompt.placeholders(template) == ALL_KEYS


def test_unknown_placeholder_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, _template(extra=" {{typo}}"))

    with pytest.raises(PromptError, match="typo"):
        prompt.load_template(path)


def test_unused_placeholder_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, _template(drop=frozenset({"max_turns"})))

    with pytest.raises(PromptError, match="max_turns"):
        prompt.load_template(path)


def test_single_braces_stay_literal() -> None:
    assert prompt.fill('{"a": 1} {{x}}', {"x": "2"}) == '{"a": 1} 2'


def test_values_that_look_like_placeholders_are_rejected(settings: Settings) -> None:
    with pytest.raises(PromptError, match="schema"):
        prompt.static_values(settings, "notes", "table {{max_turns}}")


# --- values -----------------------------------------------------------------------------------


def test_limits_come_from_settings(settings: Settings) -> None:
    custom = settings.model_copy(
        update={
            "max_charts_per_answer": 7,
            "max_chart_points": 77,
            "max_results_rows": 177,
            "max_turns": 27,
        }
    )

    values = prompt.static_values(custom, "  notes  ", "schema")

    assert values == {
        "max_charts": "7",
        "max_chart_points": "77",
        "max_rows": "177",
        "max_turns": "27",
        "global_notes": "notes",
        "schema": "schema",
    }


def test_today_follows_the_configured_timezone_not_the_server(settings: Settings) -> None:
    user = UserClaims(user_id=1, company_id=2, permission=3)
    late_utc = datetime(2026, 11, 30, 20, 0, tzinfo=UTC)  # already 1 December in UTC+8

    ulaanbaatar = prompt.run_values(settings, user, {}, now=late_utc)
    utc = prompt.run_values(settings.model_copy(update={"timezone": "UTC"}), user, {}, now=late_utc)

    assert ulaanbaatar["current_date"] == "2026-12-01"
    assert utc["current_date"] == "2026-11-30"


@pytest.mark.parametrize(
    ("permission", "filters", "expected"),
    [
        pytest.param(
            1,
            {"request": "created_user_id = 7"},
            "request WHERE created_user_id = 7",
            id="filtered",
        ),
        pytest.param(3, {}, "none", id="master"),
    ],
)
def test_run_values_describe_user_and_filters(
    settings: Settings,
    permission: Literal[1, 3],
    filters: dict[str, str],
    expected: str,
) -> None:
    user = UserClaims(user_id=7, company_id=20, permission=permission)

    values = prompt.run_values(settings, user, filters)

    assert set(values) == set(prompt.RUN_KEYS)
    assert values["user"] == "user_id=7, company_id=20"
    assert values["access_level"].startswith(str(permission))
    assert values["row_filters"] == expected
    assert values["scope"] == prompt.SCOPE[permission]


def test_invalid_timezone_is_rejected(settings: Settings) -> None:
    with pytest.raises(ValueError, match="TIMEZONE"):
        Settings(  # pyright: ignore[reportCallIssue]
            _env_file=None,  # pyright: ignore[reportCallIssue]
            **settings.model_dump(mode="json") | {"timezone": "Mars/Olympus"},
        )


# --- the instruction the model receives ---------------------------------------------------------


def _instructions(settings: Settings, deps: AgentDeps) -> str:
    agent = builder.build_agent(settings, deps.db_config, "SCHEMA-TEXT")
    ctx: Any = RunContextWrapper(context=deps)
    result = agent.instructions(ctx, agent)  # type: ignore[operator]
    assert isinstance(result, str)
    return result


@pytest.fixture
def repo_settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"prompt_path": REPO_PROMPT})


@pytest.mark.parametrize("permission", [1, 2, 3])
def test_final_instruction_has_no_unresolved_placeholder(
    repo_settings: Settings, make_deps: Callable[..., AgentDeps], permission: int
) -> None:
    text = _instructions(repo_settings, make_deps(permission))

    assert prompt.placeholders(text) == set()
    assert "SCHEMA-TEXT" in text


def test_limits_in_the_instruction_follow_settings(
    repo_settings: Settings, make_deps: Callable[..., AgentDeps]
) -> None:
    custom = repo_settings.model_copy(
        update={
            "max_charts_per_answer": 7,
            "max_chart_points": 77,
            "max_results_rows": 177,
            "max_turns": 27,
        }
    )
    deps = make_deps(1)
    deps = AgentDeps(pool=deps.pool, db_config=deps.db_config, settings=custom, user=deps.user)

    text = _instructions(custom, deps)

    for number in ("7", "77", "177", "27"):
        assert re.search(rf"(?<![\w.]){number}(?![\w.])", text), number


def test_filtered_user_is_told_which_filters_apply(
    repo_settings: Settings, make_deps: Callable[..., AgentDeps]
) -> None:
    text = _instructions(repo_settings, make_deps(1))

    assert "request WHERE created_user_id = 7" in text
    assert "user_id=7, company_id=20" in text


def test_master_is_told_nothing_is_filtered(
    repo_settings: Settings, make_deps: Callable[..., AgentDeps]
) -> None:
    text = _instructions(repo_settings, make_deps(3))

    assert "WHERE created_user_id" not in text


# --- wording ----------------------------------------------------------------------------------

BANNED = [
    pytest.param(r"\bHR\b", id="hr-threat"),
    pytest.param(r"\bconsequences\b", id="consequences"),
    pytest.param(r"\bboldly\b", id="boldly"),
    pytest.param(r"\bI (want|think|would like)\b", id="authors-voice"),
    pytest.param(r"\b(Worhub|striclty|requet)\b", id="known-typos"),
]


@pytest.mark.parametrize("pattern", BANNED)
def test_prompt_wording_avoids_threats_and_authors_voice(pattern: str) -> None:
    assert not re.search(pattern, REPO_PROMPT.read_text(encoding="utf-8"))


def test_master_scope_is_all_companies_whatever_the_user_company(
    repo_settings: Settings, make_deps: Callable[..., AgentDeps]
) -> None:
    text = _instructions(repo_settings, make_deps(3))

    assert "Default scope of every answer: all companies, with no restriction." in text
