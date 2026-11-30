import logging
import os
import re
import time
from collections.abc import AsyncGenerator
from typing import Any, Literal
from uuid import UUID

import anyio
from agents import RunConfig, Runner, TResponseInputItem, gen_trace_id

from workhub_agent.charts import ChartSpec
from workhub_agent.deps import AgentDeps
from workhub_agent.events import STATUS_FOR_TOOL, AgentEvent, EventKind
from workhub_agent.runtime import Runtime
from workhub_agent.store import TurnRecord

logger = logging.getLogger(__name__)

CHART_MARKER = re.compile(r"\[\[chart:[^\]]*\]\]")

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

    def event(self, kind: EventKind, text: str = "", chart: ChartSpec | None = None) -> AgentEvent:
        self.seq += 1
        return AgentEvent(
            run_id=self.run_id,
            seq=self.seq,
            kind=kind,
            text=text,
            chart=chart,
        )

    def status_change(self, kind: EventKind) -> AgentEvent | None:
        if kind == self.current_status:
            return None
        self.current_status = kind
        return self.event(kind)


def _as_input(
    history: list[tuple[str, str]], question: str, *, max_answer_chars: int
) -> list[TResponseInputItem]:
    """Past turns as user/assistant messages - Second class citizens."""
    items: list[TResponseInputItem] = []
    for past_question, past_answer in history:
        answer = CHART_MARKER.sub("(a chart was shown here)", past_answer)
        items.append({"role": "user", "content": past_question})
        items.append({"role": "assistant", "content": answer[:max_answer_chars]})
    items.append({"role": "user", "content": question})
    return items


async def stream_agent_events(
    runtime: Runtime,
    question: str,
    deps: AgentDeps,
    conversation_id: UUID,
) -> AsyncGenerator[AgentEvent]:

    user = deps.user
    run_id = gen_trace_id()
    emitter = _Emitter(run_id)
    t0 = time.perf_counter()
    tools_used: list[str] = []
    charts_sent = 0
    outcome: Literal["completed", "failed", "cancelled"] = "cancelled"
    error: str | None = None
    result = None

    try:
        settings = deps.settings
        history = await runtime.store.history(conversation_id, settings.history_turns)
        result = Runner.run_streamed(
            runtime.agent,
            input=_as_input(history, question, max_answer_chars=settings.history_answer_max_chars),
            context=deps,
            max_turns=settings.max_turns,
            run_config=RunConfig(
                workflow_name="Workhub agent",
                trace_id=run_id,
                group_id=str(conversation_id),
                trace_metadata={"user_id": str(user.user_id), "permission": str(user.permission)},
            ),
        )

        async for event in result.stream_events():
            if event.type == "raw_response_event":
                data = event.data
                if data.type == "response.output_text.delta":
                    if change := emitter.status_change("drafting_response"):
                        yield change

                    yield emitter.event("token", data.delta)

                elif data.type == "response.created":
                    if change := emitter.status_change("thinking"):
                        yield change

            elif event.type == "run_item_stream_event" and event.name == "tool_called":
                raw = event.item.raw_item
                tool = str(_field(raw, "name") or _field(raw, "type"))
                tools_used.append(tool)
                status = STATUS_FOR_TOOL.get(tool, "working")
                if change := emitter.status_change(status):
                    yield change

            elif event.type == "run_item_stream_event" and event.name == "tool_output":
                for chart in deps.charts[charts_sent:]:
                    yield emitter.event("chart", chart=chart)
                charts_sent = len(deps.charts)

        outcome = "completed"
        yield emitter.event("completed", str(result.final_output))

    except Exception as exc:
        # Must not be named `error`: Python unbinds the `except ... as` name when the
        # block ends, which made the `finally` below raise UnboundLocalError.
        outcome, error = "failed", f"{type(exc).__name__}: {exc}"
        logger.exception("Agent run %s failed.", run_id)
        yield emitter.event("failed", USER_ERR)

    finally:
        if result is not None and not result.is_complete:
            result.cancel()

        usage = result.context_wrapper.usage if result is not None else None
        record = TurnRecord(
            run_id=run_id,
            user_id=user.user_id,
            permission=user.permission,
            question=question,
            answer=str(result.final_output)
            if result is not None and outcome == "completed"
            else None,
            outcome=outcome,
            error=error,
            tools_used=tools_used,
            model_calls=usage.requests if usage else 0,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            duration_ms=round((time.perf_counter() - t0) * 1000),
            worker_pid=os.getpid(),
            charts=deps.charts,
        )

        with anyio.CancelScope(shield=True):
            try:
                await runtime.store.save_turn(conversation_id, record)
            except Exception:
                logger.exception("Could not save turn %s", run_id)

        logger.info(
            "run %s %s user=%s level=%s %dms tools=%s",
            run_id,
            outcome,
            user.user_id,
            user.permission,
            record.duration_ms,
            ",".join(tools_used) or "",
        )
