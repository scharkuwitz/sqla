import logging

from uuid import uuid4
from pathlib import Path
from typing import Literal

from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler

from pydantic import BaseModel

_logger = logging.getLogger("workhub_agent.runs")

class RunRecord(BaseModel):
    """One json line per run."""
    run_id: str # equal to OpenAI trace id.
    started_at: datetime
    duration_ms: int
    user_id: int | None
    question: str
    answer: str | None
    outcome: Literal["completed", "failed", "cancelled"]
    error: str | None = None # technical error users don't see.
    tools_used: list[str]
    model_calls: int
    input_tokens: int
    output_tokens: int

def setup_run_log(path: Path) -> None:
    """Send run records to a rotating JSON Lines file."""
    if _logger.handlers:
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        path, 
        maxBytes=10_000_000, 
        backupCount=10, 
        encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(handler)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False # no console logs.

def log_run(record: RunRecord) -> None:
    _logger.info(record.model_dump_json())


if __name__ == "__main__":
    demo_path = Path("logs/demo_runs.jsonl")
    setup_run_log(demo_path)
    log_run(
        RunRecord(
            run_id=str(uuid4()), 
            started_at=datetime.now(UTC),
            duration_ms=1234, 
            user_id=123,
            question="Өнгөрсөн сарын миний худалдан авалтын хүсэлтүүд?",
            answer="Та өнгөрсөн сард ямар нэг хүсэлт гаргаагүй байна.",
            outcome="completed",
            tools_used=["run_query"],
            model_calls=2,
            input_tokens=5000,
            output_tokens=300,
    ))

    log_run(
            RunRecord(
                run_id=str(uuid4()), 
                started_at=datetime.now(UTC),
                duration_ms=1234, 
                user_id=14,
                question="Өнгөрсөн сарын миний худалдан авалтын хүсэлтүүд?",
                answer="Та өнгөрсөн сард ямар нэг хүсэлт гаргаагүй байна.",
                outcome="failed",
                tools_used=["describe_schema"],
                model_calls=1,
                input_tokens=5000,
                output_tokens=300,
        ))

    log_run(
            RunRecord(
                run_id=str(uuid4()), 
                started_at=datetime.now(UTC),
                duration_ms=1234, 
                user_id=1,
                question="Өнгөрсөн сарын миний худалдан авалтын хүсэлтүүд?",
                answer="Error occured.",
                outcome="cancelled",
                tools_used=[],
                model_calls=0,
                input_tokens=5000,
                output_tokens=13,
        ))

    runlogs = demo_path.read_text(encoding="utf-8").splitlines()
    for record in runlogs:
        print(record)