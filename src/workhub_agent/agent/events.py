"""The events a run streams to the client.

`kind` is the wire protocol and stays small and fixed; what the agent is doing is not encoded in
it. Progress is a `status` event whose text the model writes itself, in Mongolian, through the
`status` argument that every tool takes (see STATUS_ARG).
"""

from typing import Literal

from pydantic import BaseModel

from workhub_agent.models import ChartSpec

# Every tool takes this argument: one short Mongolian sentence telling the user what the model is
# doing in that step. The translator lifts it out of the tool call into a `status` event.
STATUS_ARG = "status"

EventKind = Literal[
    # progress: `text` is the model's own description of the step, `tool` the tool it called
    "status",
    # reasoning summary deltas, only when REASONING_SUMMARY is enabled
    "reasoning",
    # answer text deltas
    "token",
    # a finished chart in `chart`; the answer places it with [[chart:<id>]]
    "chart",
    # last event of a run: the full answer, or a user-facing error message
    "completed",
    "failed",
]


class AgentEvent(BaseModel):
    # same id as OpenAI trace log record.
    run_id: str
    seq: int
    kind: EventKind
    # status, reasoning, token, completed or failed text.
    text: str = ""
    tool: str | None = None  # only set when kind == "status"
    chart: ChartSpec | None = None  # only set when kind == "chart"
