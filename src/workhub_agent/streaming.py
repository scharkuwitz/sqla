import asyncio
import time
import logging

from workhub_agent.deps import AgentDeps
from workhub_agent.events import AgentEvent, EventKind, STATUS_FOR_TOOL
from workhub_agent.logger import RunRecord, log_run

from collections.abc import AsyncGenerator
from agents import Agent, gen_trace_id, Runner, RunConfig

from datetime import datetime, UTC
from typing import Any, Literal

logger = logging.getLogger(__name__)

USER_ERR = "Уучлаарай, AI процессийн явцад алдаа гарлаа. Дараа дахин оролдоно уу."

def _field(obj: Any, name: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name)

class _Emitter:
    """Numbers events in a run. Avoids repeating the same status."""
    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.seq = 0
        self.current_status: EventKind | None = None

    def event(self, kind: EventKind, text: str = "") -> AgentEvent:
        self.seq += 1
        return AgentEvent(
            run_id=self.run_id,
            seq=self.seq,
            kind=kind,
            text=text,
        )

    def status_change(self, kind: EventKind) -> AgentEvent | None:
        if kind == self.current_status:
            return None
        self.current_status = kind
        return self.event(kind)

async def stream_agent_events(
        agent: Agent[AgentDeps],
        question: str, 
        deps: AgentDeps,
        run_log_active: bool=False,
    ) -> AsyncGenerator[AgentEvent]:

    run_id = gen_trace_id()
    
    result = Runner.run_streamed(
        agent,
        input=question,
        context=deps,
        max_turns=deps.settings.max_turns,
        run_config=RunConfig(
            workflow_name="Workhub agent",
            trace_id=run_id,
            trace_metadata={"user_id": str(deps.user_id)}
        ),
    )
    emitter = _Emitter(run_id=run_id)
    started_at, t0 = datetime.now(UTC), time.perf_counter()
    tools_used: list[str] = []
    outcome: Literal["completed", "failed", "cancelled"] = "cancelled"
    error: str | None = None

    try:
        async for event in result.stream_events():
            if event.type == "raw_response_event":
                kind = event.data.type
                if kind == "response.output_text.delta":
                    if change := emitter.status_change("drafting_response"):
                        yield change

                    yield emitter.event("token", event.data.delta)

                elif kind == "response.created":
                    if change := emitter.status_change("thinking"):
                        yield change

            elif event.type == "run_item_stream_event" and event.name == "tool_called":
                raw = event.item.raw_item
                tool = str(_field(raw, "name") or _field(raw, "type"))
                tools_used.append(tool)
                status = STATUS_FOR_TOOL.get(tool, "working")
                if change := emitter.status_change(status):
                    yield change

        outcome = "completed"
        yield emitter.event("completed")

    except Exception as error:
        outcome, error = "failed", f"{type(error).__name__}: {error}"
        logger.exception("Agent run %s failed.", run_id)
        yield emitter.event("failed", USER_ERR)

    finally:
        if not result.is_complete:
            result.cancel()

        usage = result.context_wrapper.usage
        if run_log_active:
            log_run(RunRecord(
                run_id=run_id,
                started_at=started_at,
                duration_ms=round((time.perf_counter() - t0) * 1000),
                user_id=deps.user_id,
                question=question,
                answer=result.final_output if outcome == "completed" else None,
                outcome=outcome,
                error=error,
                tools_used=tools_used,
                model_calls=usage.requests,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            ))

