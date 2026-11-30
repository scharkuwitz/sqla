import json
import logging
import os
import re
import time
from collections.abc import AsyncGenerator
from typing import Any, Literal, Protocol
from uuid import UUID

import anyio
from agents import Agent, RunConfig, Runner, StreamEvent, TResponseInputItem, gen_trace_id

from workhub_agent.agent.context import AgentDeps
from workhub_agent.agent.events import STATUS_ARG, AgentEvent, EventKind
from workhub_agent.models import ChartSpec
from workhub_agent.store.conversations import TurnRecord

logger = logging.getLogger(__name__)

CHART_MARKER = re.compile(r"\[\[chart:[^\]]*\]\]")

USER_ERR = "Уучлаарай, AI процессийн явцад алдаа гарлаа. Дараа дахин оролдоно уу."


class TurnStore(Protocol):
    """The part of ConversationStore a run needs."""

    async def history(self, conversation_id: UUID, limit: int) -> list[tuple[str, str]]: ...

    async def save_turn(self, conversation_id: UUID, record: TurnRecord) -> None: ...


def _field(obj: Any, name: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def status_argument(raw_tool_call: Any) -> str:
    """The `status` the model wrote into a function call's arguments; "" when there is none
    (hosted tools, or arguments that are not a JSON object)."""
    arguments = _field(raw_tool_call, "arguments")
    if not isinstance(arguments, str):
        return ""
    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError:
        return ""
    value = parsed.get(STATUS_ARG) if isinstance(parsed, dict) else None
    return value.strip() if isinstance(value, str) else ""


class EventTranslator:
    """Turns the SDK stream events of one run into numbered AgentEvents. No I/O.

    A tool call becomes a `status` event carrying the model's own description of the step (its
    `status` argument); a status identical to the previous one is not repeated. Charts that the
    render_chart tool appended to `charts` (the run's `AgentDeps.charts`) are sent after the
    next tool output.
    """

    def __init__(self, run_id: str, charts: list[ChartSpec]) -> None:
        self.run_id = run_id
        self.seq = 0
        self.last_status: str | None = None
        self.tools_used: list[str] = []
        self._charts = charts
        self._charts_sent = 0
        self._reasoning_sent = False

    def event(
        self,
        kind: EventKind,
        text: str = "",
        *,
        tool: str | None = None,
        chart: ChartSpec | None = None,
    ) -> AgentEvent:
        self.seq += 1
        return AgentEvent(
            run_id=self.run_id, seq=self.seq, kind=kind, text=text, tool=tool, chart=chart
        )

    def _status(self, text: str, tool: str) -> list[AgentEvent]:
        if not text or text == self.last_status:
            return []
        self.last_status = text
        return [self.event("status", text, tool=tool)]

    def _reasoning(self, text: str) -> list[AgentEvent]:
        self._reasoning_sent = True
        return [self.event("reasoning", text)]

    def translate(self, sdk_event: StreamEvent) -> list[AgentEvent]:
        if sdk_event.type == "raw_response_event":
            data = sdk_event.data
            if data.type == "response.output_text.delta":
                return [self.event("token", data.delta)]
            if data.type == "response.reasoning_summary_text.delta":
                return self._reasoning(data.delta)
            if data.type == "response.reasoning_summary_part.added" and self._reasoning_sent:
                return self._reasoning("\n\n")  # keep summary paragraphs apart

        elif sdk_event.type == "run_item_stream_event":
            if sdk_event.name == "tool_called":
                raw = sdk_event.item.raw_item
                tool = str(_field(raw, "name") or _field(raw, "type"))
                self.tools_used.append(tool)
                return self._status(status_argument(raw), tool)
            if sdk_event.name == "tool_output":
                new_charts = self._charts[self._charts_sent :]
                self._charts_sent = len(self._charts)
                return [self.event("chart", chart=chart) for chart in new_charts]

        return []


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
    agent: Agent[AgentDeps],
    store: TurnStore,
    question: str,
    deps: AgentDeps,
    conversation_id: UUID,
) -> AsyncGenerator[AgentEvent]:
    """Run the agent on one question and stream its events. The turn is saved to `store` in
    every case: completed, failed, or cancelled because the consumer stopped iterating."""
    user = deps.user
    run_id = gen_trace_id()
    translator = EventTranslator(run_id, deps.charts)
    t0 = time.perf_counter()
    outcome: Literal["completed", "failed", "cancelled"] = "cancelled"
    error: str | None = None
    result = None

    try:
        settings = deps.settings
        history = await store.history(conversation_id, settings.history_turns)
        result = Runner.run_streamed(
            agent,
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

        async for sdk_event in result.stream_events():
            for event in translator.translate(sdk_event):
                yield event

        outcome = "completed"
        yield translator.event("completed", str(result.final_output))

    except Exception as exc:
        # Must not be named `error`: Python unbinds the `except ... as` name when the
        # block ends, which made the `finally` below raise UnboundLocalError.
        outcome, error = "failed", f"{type(exc).__name__}: {exc}"
        logger.exception("Agent run %s failed.", run_id)
        yield translator.event("failed", USER_ERR)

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
            tools_used=translator.tools_used,
            model_calls=usage.requests if usage else 0,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            duration_ms=round((time.perf_counter() - t0) * 1000),
            worker_pid=os.getpid(),
            charts=deps.charts,
        )

        with anyio.CancelScope(shield=True):
            try:
                await store.save_turn(conversation_id, record)
            except Exception:
                logger.exception("Could not save turn %s", run_id)

        logger.info(
            "run %s %s user=%s level=%s %dms tools=%s",
            run_id,
            outcome,
            user.user_id,
            user.permission,
            record.duration_ms,
            ",".join(translator.tools_used) or "",
        )
