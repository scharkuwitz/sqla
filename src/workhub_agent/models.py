"""Value types shared across layers: query results and chart specifications."""

import json
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool

    def to_json(self, result_id: str | None = None) -> str:
        payload: dict[str, Any] = {"result_id": result_id} if result_id else {}
        payload |= {
            "columns": self.columns,
            "rows": self.rows,
            "row_count": len(self.rows),
            "truncated": self.truncated,
        }

        if self.truncated:
            payload["hint"] = "Results truncated.Process data efficiently.Use filter or grouping."

        return json.dumps(payload, default=str, ensure_ascii=False)


@dataclass(frozen=True)
class SavedResult:
    """DBMS query results with the chart purpose."""

    purpose: str
    result: QueryResult


ChartType = Literal["bar", "line", "pie"]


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
