"""Startup check of the conversation tables (no database: `schema_problems` is pure)."""

from dataclasses import replace

import pytest

from workhub_agent.store.conversations import (
    REQUIRED_TABLES,
    ColumnState,
    TableState,
    schema_problems,
)

# Columns a healthy database generates itself (the INSERTs omit them).
GENERATED = {
    "conversations": {"id": None, "created_at": None, "updated_at": None},
    "turns": {"id": True, "created_at": None},  # turns.id is serial-backed and usable
}


def _state(name: str) -> dict[str, ColumnState]:
    # Columns the INSERT sets are NOT NULL; the rest (e.g. deleted_at) are nullable.
    columns = {
        column: ColumnState(not_null=column in REQUIRED_TABLES[name].insert)
        for column in REQUIRED_TABLES[name].columns
    }
    for column, usable in GENERATED[name].items():
        columns[column] = ColumnState(not_null=True, generated=True, sequence_usable=usable)
    return columns


def _tables(**changes: dict[str, ColumnState] | None) -> dict[str, TableState | None]:
    tables: dict[str, TableState | None] = {
        name: TableState(_state(name)) for name in REQUIRED_TABLES
    }
    for name, columns in changes.items():
        tables[name] = None if columns is None else TableState(columns)
    return tables


def test_complete_schema_has_no_problems() -> None:
    assert schema_problems(True, _tables()) == []


def test_extra_nullable_and_defaulted_columns_are_fine() -> None:
    turns = _state("turns")
    turns["note"] = ColumnState()  # nullable
    turns["flag"] = ColumnState(not_null=True, generated=True)  # NOT NULL but defaulted
    assert schema_problems(True, _tables(turns=turns)) == []


@pytest.mark.parametrize(
    ("usage", "expected"), [(None, "does not exist"), (False, "no USAGE on schema")]
)
def test_unusable_schema(usage: bool | None, expected: str) -> None:
    [problem] = schema_problems(usage, {})
    assert expected in problem


def test_missing_table() -> None:
    [problem] = schema_problems(True, _tables(turns=None))
    assert problem == "table agent.turns does not exist"


def test_missing_columns_are_named() -> None:
    turns = _state("turns")
    del turns["charts"]
    [problem] = schema_problems(True, _tables(turns=turns))
    assert problem == "table agent.turns is missing columns: charts"


def test_table_without_id_column_reports_instead_of_crashing() -> None:
    turns = _state("turns")
    del turns["id"]
    problems = schema_problems(True, _tables(turns=turns))
    assert problems == ["table agent.turns is missing columns: id"]


def test_missing_privileges_name_the_columns() -> None:
    conversations = _state("conversations")
    conversations["company_id"] = ColumnState(not_null=True, can_insert=False)
    conversations["title"] = ColumnState(can_select=False, can_update=False)
    problems = schema_problems(True, _tables(conversations=conversations))
    assert problems == [
        "role lacks SELECT on agent.conversations(title)",
        "role lacks INSERT on agent.conversations(company_id)",
        "role lacks UPDATE on agent.conversations(title)",
    ]


def test_column_level_update_grant_is_enough() -> None:
    """UPDATE on only the columns the store sets passes; other columns may stay read-only."""
    conversations = _state("conversations")
    for column in ("id", "user_id", "company_id", "created_at"):
        conversations[column] = replace(conversations[column], can_update=False)
    assert schema_problems(True, _tables(conversations=conversations)) == []


def test_omitted_not_null_column_without_default_is_a_problem() -> None:
    """turns.id without a default (or identity): every INSERT would fail."""
    turns = _state("turns")
    turns["id"] = ColumnState(not_null=True, generated=False)
    [problem] = schema_problems(True, _tables(turns=turns))
    assert problem.startswith("column agent.turns.id is NOT NULL without a default")


def test_unknown_not_null_column_without_default_is_a_problem() -> None:
    turns = _state("turns")
    turns["tenant"] = ColumnState(not_null=True, generated=False)
    [problem] = schema_problems(True, _tables(turns=turns))
    assert "agent.turns.tenant" in problem


def test_unusable_sequence_is_named() -> None:
    turns = _state("turns")
    turns["id"] = ColumnState(not_null=True, generated=True, sequence_usable=False)
    assert schema_problems(True, _tables(turns=turns)) == [
        "role cannot use the sequence that generates agent.turns.id"
    ]


def test_sequence_behind_an_inserted_column_is_not_needed() -> None:
    turns = _state("turns")
    turns["run_id"] = ColumnState(not_null=True, generated=True, sequence_usable=False)
    assert schema_problems(True, _tables(turns=turns)) == []
