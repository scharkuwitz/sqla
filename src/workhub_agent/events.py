from typing import Literal
from pydantic import BaseModel

EventKind = Literal[
    # action events
    "thinking",
    "database_search",
    "schema_lookup",
    "working", # marks tools that doesn't have dedicated status
    # "drafting_response",

    # content generation
    "token",

    # ending events
    "completed",
    "failed",

    # charts
    "payload",
]

STATUS_FOR_TOOL: dict[str, EventKind] = {
    "run_query": "database_search",
    "describe_table": "schema_lookup",
}

class AgentEvent(BaseModel):
    # same id as OpenAI trace log record.
    run_id: str
    seq: int
    kind: EventKind
    # used by token, completed or failed.
    text: str = ""