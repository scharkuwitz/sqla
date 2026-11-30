"""The agent's system prompt: a template file filled in two passes.

`config/prompt.md` holds the wording. Placeholders are written `{{name}}` (plain braces stay
literal, so the template can contain JSON or SQL). The first pass fills what is fixed for the
process (limits from Settings, domain notes, schema text); the second fills what changes per
run (date, user, row filters). Keeping the per-run values at the end of the prompt leaves the
long fixed part cacheable.
"""

import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from workhub_agent.auth import ACCESS_LEVELS, UserClaims
from workhub_agent.settings import Settings

SCOPE = {
    1: "the user's own requests only",
    2: "all requests of the user's own company",
    3: "all companies, with no restriction",
}

PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")

STATIC_KEYS = (
    "max_charts",
    "max_chart_points",
    "max_rows",
    "max_turns",
    "global_notes",
    "schema",
)
RUN_KEYS = ("current_date", "user", "access_level", "scope", "row_filters")


class PromptError(ValueError):
    """The prompt template and its values do not match."""


def placeholders(template: str) -> set[str]:
    return set(PLACEHOLDER.findall(template))


def fill(template: str, values: Mapping[str, str]) -> str:
    """Substitutes the placeholders named in `values`; others stay for a later pass."""
    return PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def load_template(path: Path) -> str:
    """Reads the template and rejects placeholders that no pass will ever fill."""
    template = path.read_text(encoding="utf-8")
    unknown = placeholders(template) - {*STATIC_KEYS, *RUN_KEYS}
    if unknown:
        raise PromptError(f"{path} uses unknown placeholders: {', '.join(sorted(unknown))}")
    missing = {*STATIC_KEYS, *RUN_KEYS} - placeholders(template)
    if missing:
        raise PromptError(f"{path} never uses: {', '.join(sorted(missing))}")
    return template


def static_values(settings: Settings, global_notes: str, schema_text: str) -> dict[str, str]:
    for name, text in (("global_notes", global_notes), ("schema", schema_text)):
        if placeholders(text):
            raise PromptError(
                f"{name} contains {{{{...}}}} text that would be read as a placeholder"
            )
    return {
        "max_charts": str(settings.max_charts_per_answer),
        "max_chart_points": str(settings.max_chart_points),
        "max_rows": str(settings.max_results_rows),
        "max_turns": str(settings.max_turns),
        "global_notes": global_notes.strip(),
        "schema": schema_text,
    }


def run_values(
    settings: Settings, user: UserClaims, filters: Mapping[str, str], now: datetime | None = None
) -> dict[str, str]:
    zone = ZoneInfo(settings.timezone)
    today = (now or datetime.now(zone)).astimezone(zone).date()
    return {
        "current_date": today.isoformat(),
        "user": f"user_id={user.user_id}, company_id={user.company_id}",
        "access_level": f"{user.permission} ({ACCESS_LEVELS[user.permission]})",
        "scope": SCOPE[user.permission],
        "row_filters": (
            "; ".join(f"{table} WHERE {predicate}" for table, predicate in filters.items())
            if filters
            else "none"
        ),
    }


def render(template: str, static: Mapping[str, str], run: Mapping[str, str]) -> str:
    return fill(fill(template, static), run)
