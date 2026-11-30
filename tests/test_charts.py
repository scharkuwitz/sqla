from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from workhub_agent.agent.charts import ChartRejected, build_chart
from workhub_agent.models import QueryResult, SavedResult


def saved(columns, rows, truncated=False):
    return SavedResult(
        purpose="test", result=QueryResult(columns=columns, rows=rows, truncated=truncated)
    )


MONTHLY = saved(
    ["month", "requests"],
    [[date(2026, 1, 1), 120], [date(2026, 2, 1), Decimal("98")], [date(2026, 3, 1), 43]],
)

BY_GROUP = saved(
    ["month", "subsidiary", "requests"],
    [
        ["2026-01", "Suu", 95],
        ["2026-01", "Ramada", 25],
        ["2026-02", "Suu", 56],
        ["2026-03", "Ramada", 42],
    ],
)


def chart(source, **overrides):
    args: dict[str, Any] = dict(
        kind="line", x="month", y=["requests"], series=None, title="t", y_title="", max_points=60
    )
    return build_chart("chart_1", "r1", source, **(args | overrides))


def test_wide_result_becomes_one_dataset() -> None:
    spec = chart(MONTHLY)
    assert spec.labels == ["2026-01-01", "2026-02-01", "2026-03-01"]
    assert spec.datasets[0].data == [120.0, 98.0, 43.0]


def test_long_result_is_pivoted_with_gaps() -> None:
    spec = chart(BY_GROUP, series="subsidiary")
    assert spec.labels == ["2026-01", "2026-02", "2026-03"]
    assert {d.label: d.data for d in spec.datasets} == {
        "Suu": [95.0, 56.0, None],
        "Ramada": [25.0, None, 42.0],
    }


@pytest.mark.parametrize(
    ("source", "overrides"),
    [
        pytest.param(BY_GROUP, {}, id="repeated-x-without-series"),
        pytest.param(MONTHLY, {"y": ["month"]}, id="non-numeric-y"),
        pytest.param(saved(["month", "requests"], [["a", 1]], truncated=True), {}, id="truncated"),
        pytest.param(saved(["month", "requests"], []), {}, id="empty"),
        pytest.param(MONTHLY, {"x": "week"}, id="missing-column"),
        pytest.param(MONTHLY, {"max_points": 2}, id="too-many-points"),
        pytest.param(BY_GROUP, {"series": "subsidiary", "kind": "pie"}, id="pie-with-two-series"),
    ],
)
def test_unsuitable_results_are_rejected_with_advice(source, overrides) -> None:
    with pytest.raises(ChartRejected):
        chart(source, **overrides)
