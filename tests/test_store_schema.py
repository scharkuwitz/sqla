"""Startup check of the conversation tables (no database: `schema_problems` is pure)."""

import pytest

from workhub_agent.store.conversations import (
    REQUIRED_TABLES,
    TableState,
    schema_problems,
)


def _complete(**overrides: TableState | None) -> dict[str, TableState | None]:
    tables: dict[str, TableState | None] = {
        name: TableState(
            columns=frozenset(req.columns),
            privileges=frozenset(req.privileges),
            sequence_usage=True if name == "turns" else None,
        )
        for name, req in REQUIRED_TABLES.items()
    }
    tables.update(overrides)
    return tables


def test_complete_schema_has_no_problems() -> None:
    assert schema_problems(True, _complete()) == []


def test_extra_columns_and_privileges_are_fine() -> None:
    turns = REQUIRED_TABLES["turns"]
    extra = TableState(
        columns=frozenset(turns.columns) | {"new_column"},
        privileges=frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"}),
        sequence_usage=True,
    )
    assert schema_problems(True, _complete(turns=extra)) == []


@pytest.mark.parametrize(
    ("usage", "expected"), [(None, "does not exist"), (False, "no USAGE on schema")]
)
def test_unusable_schema(usage: bool | None, expected: str) -> None:
    [problem] = schema_problems(usage, {})
    assert expected in problem


def test_missing_table() -> None:
    [problem] = schema_problems(True, _complete(turns=None))
    assert "agent.turns does not exist" in problem


def test_missing_columns_are_named() -> None:
    turns = REQUIRED_TABLES["turns"]
    state = TableState(
        columns=frozenset(turns.columns) - {"charts"},
        privileges=frozenset(turns.privileges),
        sequence_usage=True,
    )
    [problem] = schema_problems(True, _complete(turns=state))
    assert problem == "table agent.turns is missing columns: charts"


def test_missing_privileges_are_named() -> None:
    conversations = REQUIRED_TABLES["conversations"]
    state = TableState(columns=frozenset(conversations.columns), privileges=frozenset({"SELECT"}))
    [problem] = schema_problems(True, _complete(conversations=state))
    assert problem == "role lacks INSERT, UPDATE on agent.conversations"


def test_turns_sequence_usage_is_required() -> None:
    turns = REQUIRED_TABLES["turns"]
    state = TableState(
        columns=frozenset(turns.columns),
        privileges=frozenset(turns.privileges),
        sequence_usage=False,
    )
    [problem] = schema_problems(True, _complete(turns=state))
    assert "USAGE on the id sequence of agent.turns" in problem
