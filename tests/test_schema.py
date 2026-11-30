from workhub_agent.data.config import TableSemantics
from workhub_agent.data.schema import render_table

LIVE = [("id", "integer"), ("name", "text"), ("password", "text"), ("Email", "text")]


def test_hidden_columns_are_left_out_of_the_schema_text() -> None:
    semantics = TableSemantics(
        description="People.",
        columns={"name": "Display name."},
        hidden_columns=["password", "email"],
    )

    text = render_table("users", LIVE, semantics)

    assert "Columns: id integer, name text" in text
    assert "password" not in text and "Email" not in text
    assert "- name: Display name." in text


def test_all_live_columns_are_listed_when_none_are_hidden() -> None:
    text = render_table("t", LIVE, TableSemantics())

    assert "Columns: id integer, name text, password text, Email text" in text
