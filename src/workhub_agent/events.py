from typing import Literal

from pydantic import BaseModel

from workhub_agent.charts import ChartSpec

EventKind = Literal[
    # action events
    "thinking",
    "database_search",
    "schema_lookup",
    "preparing_chart",
    "working",  # marks tools that doesn't have dedicated status
    "drafting_response",
    # content generation
    "token",
    "chart",  # finished chart. in `chart`; the text places it with [[chart:<id>]]
    # ending events
    "completed",
    "failed",
    # charts
    "payload",
]

STATUS_FOR_TOOL: dict[str, EventKind] = {
    "run_query": "database_search",
    "describe_table": "schema_lookup",
    "render_chart": "preparing_chart",
}


class AgentEvent(BaseModel):
    # same id as OpenAI trace log record.
    run_id: str
    seq: int
    kind: EventKind
    # used by token, completed or failed.
    text: str = ""
    chart: ChartSpec | None = None  # only set when kind == "chart"
