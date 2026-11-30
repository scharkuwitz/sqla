from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel

from workhub_agent.db import QueryResult

MAX_SERIES = 8
MAX_PIE_SLICES = 8

ChartType = Literal["bar", "line", "pie"]


class ChartRejected(ValueError):
    """Charts not constructed from the current data."""


@dataclass(frozen=True)
class SavedResult:
    """DBMS query results with the chart purpose."""

    purpose: str
    result: QueryResult


class Dataset(BaseModel):
    label: str
    data: list[float | None]


class ChartSpec(BaseModel):
    """Chart.js graphics specification."""

    id: str
    type: ChartType
    title: str
    labels: list[str]
    datasets: list[Dataset]
    x_title: str
    y_title: str
    source: str


def _number(value: Any, column: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ChartRejected(
            f"""Column '{column}' is not numeric (found {value!r}).
            Plot aggregate column like COUNT, SUM or AVG."""
        )
    return float(value)


def _label(value: Any) -> str:
    if value is None:
        return "(none)"
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def build_chart(
    chart_id: str,
    result_id: str,
    saved: SavedResult,
    *,
    kind: ChartType,
    x: str,
    y: list[str],
    series: str | None,
    title: str,
    y_title: str,
    max_points: int,
) -> ChartSpec:
    result = saved.result
    if result.truncated:
        raise ChartRejected(
            f"""{result_id} was cut off at {len(result.rows)} rows, so a chart
            would be incomplete. Run an aggregated query (GROUP BY) returning
            fewer rows, then chart the result out."""
        )

    if not result.rows:
        raise ChartRejected(
            f"{result_id} has no rows. Tell user no data matched instead of charting."
        )
    missing = [c for c in [x, *y, *([series] if series else [])] if c not in result.columns]
    if missing:
        raise ChartRejected(
            f"Columns {missing} are not in {result_id}. Received columns are: {result.columns}"
        )

    col_id = {name: i for i, name in enumerate(result.columns)}

    if series:
        # long format -> pivot into wide format datasets
        if len(y) != 1:
            raise ChartRejected("With series=..., give exactly one y column.")

        labels: dict[str, None] = {}
        groups: dict[str, dict[str, float | None]] = {}

        for row in result.rows:
            label, group = _label(row[col_id[x]]), _label(row[col_id[series]])
            labels[label] = None
            points = groups.setdefault(group, {})
            if label in points:
                raise ChartRejected(
                    f"""'{group}' has more than one row for {x} = {label} in
                    {result_id}. Aggregate with GROUP BY {x}, {series} first."""
                )
            points[label] = _number(row[col_id[y[0]]], y[0])

        label_list = list(labels)
        datasets = [
            Dataset(label=g, data=[pts.get(lb) for lb in label_list]) for g, pts in groups.items()
        ]

    else:
        label_list = [_label(row[col_id[x]]) for row in result.rows]
        if len(set(label_list)) != len(label_list):
            raise ChartRejected(
                f"""Values in '{x}' repeat in {result_id}, so it isn't one row per {x}. Aggregate with
                GROUP BY {x}, or pass series=<column> if the repeats belong to different groups."""
            )

        datasets = [
            Dataset(label=c, data=[_number(row[col_id[c]], c) for row in result.rows]) for c in y
        ]

    if len(label_list) > max_points:
        raise ChartRejected(
            f"""{len(label_list)} points is too many for a readable chart (max {max_points}).
            Group into larger periods or keep the top categories, then chart the new result."""
        )
    if len(datasets) > MAX_SERIES:
        raise ChartRejected(
            f"{len(datasets)} series is too many (max {MAX_SERIES}). Keep the largest groups."
        )
    if kind == "pie" and (len(datasets) != 1 or len(label_list) > MAX_PIE_SLICES):
        raise ChartRejected(
            f"A pie shows one series with at most {MAX_PIE_SLICES} slices. Use a bar chart instead."
        )

    return ChartSpec(
        id=chart_id,
        type=kind,
        title=title,
        labels=label_list,
        datasets=datasets,
        x_title=x,
        y_title=y_title,
        source=f"{result_id}: {saved.purpose}",
    )
