"""Event translation and turn persistence, driven by synthetic SDK stream events (no OpenAI)."""

import json
from collections.abc import AsyncIterator, Callable
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from agents import (
    Agent,
    AgentUpdatedStreamEvent,
    RawResponsesStreamEvent,
    RunItemStreamEvent,
    StreamEvent,
    TResponseInputItem,
    Usage,
)
from agents.items import MessageOutputItem, ToolCallItem, ToolCallOutputItem
from openai.types.responses import (
    ResponseCreatedEvent,
    ResponseFunctionToolCall,
    ResponseFunctionWebSearch,
    ResponseOutputMessage,
    ResponseReasoningSummaryPartAddedEvent,
    ResponseReasoningSummaryTextDeltaEvent,
    ResponseTextDeltaEvent,
)

from workhub_agent.agent import streaming
from workhub_agent.agent.context import AgentDeps
from workhub_agent.agent.events import AgentEvent
from workhub_agent.agent.streaming import USER_ERR, EventTranslator, stream_agent_events
from workhub_agent.models import ChartSpec, Dataset
from workhub_agent.store.conversations import TurnRecord

AGENT = Agent[Any](name="test")


# --- synthetic SDK events -------------------------------------------------------------------


def response_created() -> StreamEvent:
    return RawResponsesStreamEvent(
        data=ResponseCreatedEvent.model_construct(type="response.created")
    )


def delta(text: str) -> StreamEvent:
    return RawResponsesStreamEvent(
        data=ResponseTextDeltaEvent.model_construct(type="response.output_text.delta", delta=text)
    )


def reasoning_part() -> StreamEvent:
    return RawResponsesStreamEvent(
        data=ResponseReasoningSummaryPartAddedEvent.model_construct(
            type="response.reasoning_summary_part.added"
        )
    )


def reasoning_delta(text: str) -> StreamEvent:
    return RawResponsesStreamEvent(
        data=ResponseReasoningSummaryTextDeltaEvent.model_construct(
            type="response.reasoning_summary_text.delta", delta=text
        )
    )


def tool_called(
    name: str, status: str | None = "Ажиллаж байна", arguments: str = ""
) -> StreamEvent:
    """A function call as the model wrote it; `status` goes into its JSON arguments."""
    if not arguments:
        arguments = json.dumps({"status": status} if status is not None else {})
    raw = ResponseFunctionToolCall(
        arguments=arguments, call_id=f"call_{name}", name=name, type="function_call"
    )
    return RunItemStreamEvent(name="tool_called", item=ToolCallItem(agent=AGENT, raw_item=raw))


def hosted_tool_called() -> StreamEvent:
    """A hosted tool call: its raw item has a `type` but no `name`."""
    raw = ResponseFunctionWebSearch.model_construct(
        id="ws_1", status="completed", type="web_search_call"
    )
    return RunItemStreamEvent(name="tool_called", item=ToolCallItem(agent=AGENT, raw_item=raw))


def tool_output() -> StreamEvent:
    raw: Any = {"call_id": "call_1", "output": "ok", "type": "function_call_output"}
    return RunItemStreamEvent(
        name="tool_output", item=ToolCallOutputItem(agent=AGENT, raw_item=raw, output="ok")
    )


def message_created() -> StreamEvent:
    raw = ResponseOutputMessage.model_construct(id="m", type="message", role="assistant")
    return RunItemStreamEvent(
        name="message_output_created", item=MessageOutputItem(agent=AGENT, raw_item=raw)
    )


def chart(chart_id: str) -> ChartSpec:
    return ChartSpec(
        id=chart_id,
        type="bar",
        title="t",
        labels=["a"],
        datasets=[Dataset(label="n", data=[1.0])],
        x_title="x",
        y_title="",
        source="r1: test",
    )


def kinds(events: list[AgentEvent]) -> list[str]:
    return [e.kind for e in events]


# --- EventTranslator ------------------------------------------------------------------------


def test_tool_calls_become_statuses_in_the_models_own_words() -> None:
    t = EventTranslator("run", [])

    events = t.translate(tool_called("run_query", "Хүсэлтүүдийг сараар тоолж байна"))

    assert kinds(events) == ["status"]
    assert (events[0].text, events[0].tool) == ("Хүсэлтүүдийг сараар тоолж байна", "run_query")


def test_a_status_is_not_repeated_until_it_changes() -> None:
    t = EventTranslator("run", [])

    assert kinds(t.translate(tool_called("run_query", "А"))) == ["status"]
    assert t.translate(tool_called("run_query", "А")) == []
    assert kinds(t.translate(tool_called("render_chart", "Б"))) == ["status"]
    assert kinds(t.translate(tool_called("run_query", "А"))) == ["status"]


def test_the_status_is_trimmed() -> None:
    t = EventTranslator("run", [])

    [event] = t.translate(tool_called("run_query", "  Шалгаж байна \n"))

    assert event.text == "Шалгаж байна"


@pytest.mark.parametrize(
    ("event", "tool"),
    [
        pytest.param(tool_called("run_query", None), "run_query", id="no-status"),
        pytest.param(tool_called("run_query", "   "), "run_query", id="blank-status"),
        pytest.param(tool_called("run_query", arguments="{not json"), "run_query", id="bad-json"),
        pytest.param(tool_called("run_query", arguments='["a"]'), "run_query", id="not-object"),
        pytest.param(
            tool_called("run_query", arguments='{"status": 3}'), "run_query", id="not-text"
        ),
        pytest.param(hosted_tool_called(), "web_search_call", id="hosted-tool"),
    ],
)
def test_tool_calls_without_a_status_are_recorded_silently(event: StreamEvent, tool: str) -> None:
    t = EventTranslator("run", [])

    assert t.translate(event) == []
    assert t.tools_used == [tool]


def test_model_responses_starting_send_nothing() -> None:
    t = EventTranslator("run", [])

    assert t.translate(response_created()) == []


def test_text_deltas_become_tokens() -> None:
    t = EventTranslator("run", [])

    events = [e for d in ("Сайн ", "байна") for e in t.translate(delta(d))]

    assert kinds(events) == ["token", "token"]
    assert [e.text for e in events] == ["Сайн ", "байна"]


def test_reasoning_summaries_stream_with_paragraphs_kept_apart() -> None:
    t = EventTranslator("run", [])

    events = [
        e
        for sdk_event in (
            reasoning_part(),
            reasoning_delta("Plan"),
            reasoning_part(),
            reasoning_delta("Query"),
        )
        for e in t.translate(sdk_event)
    ]

    assert kinds(events) == ["reasoning"] * 3
    assert "".join(e.text for e in events) == "Plan\n\nQuery"


def test_events_are_numbered_in_order_with_the_run_id() -> None:
    t = EventTranslator("trace_1", [])

    events = [
        *t.translate(tool_called("run_query")),
        *t.translate(delta("a")),
        t.event("completed"),
    ]

    assert [e.seq for e in events] == [1, 2, 3]
    assert {e.run_id for e in events} == {"trace_1"}


def test_repeated_tool_calls_are_all_recorded() -> None:
    t = EventTranslator("run", [])
    for _ in range(3):
        t.translate(tool_called("run_query"))

    assert t.tools_used == ["run_query"] * 3


def test_new_charts_are_sent_once_after_a_tool_output() -> None:
    charts: list[ChartSpec] = []
    t = EventTranslator("run", charts)

    assert t.translate(tool_output()) == []
    charts.append(chart("Chart_1"))  # what render_chart does to AgentDeps.charts
    first = t.translate(tool_output())
    assert kinds(first) == ["chart"] and first[0].chart == charts[0]
    assert t.translate(tool_output()) == []

    charts.extend([chart("Chart_2"), chart("Chart_3")])
    assert [e.chart.id for e in t.translate(tool_output()) if e.chart] == ["Chart_2", "Chart_3"]


def test_other_events_are_ignored() -> None:
    t = EventTranslator("run", [])

    assert t.translate(message_created()) == []
    assert t.translate(AgentUpdatedStreamEvent(new_agent=AGENT)) == []
    assert t.seq == 0


# --- stream_agent_events ----------------------------------------------------------------------


class FakeStore:
    def __init__(self, history: list[tuple[str, str]] | None = None) -> None:
        self._history = history or []
        self.saved: list[tuple[UUID, TurnRecord]] = []

    async def history(self, conversation_id: UUID, limit: int) -> list[tuple[str, str]]:
        return self._history[-limit:]

    async def save_turn(self, conversation_id: UUID, record: TurnRecord) -> None:
        self.saved.append((conversation_id, record))


class FakeRun:
    """Stands in for RunResultStreaming: replays events, optionally failing afterwards."""

    def __init__(
        self,
        events: list[StreamEvent],
        *,
        deps: AgentDeps,
        final_output: str = "",
        error: Exception | None = None,
        charts_after: dict[int, ChartSpec] | None = None,
    ) -> None:
        self._events, self._deps, self._error = events, deps, error
        self._charts_after = charts_after or {}
        self.final_output = final_output
        self.is_complete = False
        self.cancelled = False
        self.input: list[TResponseInputItem] = []
        self.context_wrapper = SimpleNamespace(
            usage=Usage(requests=2, input_tokens=100, output_tokens=20)
        )

    async def stream_events(self) -> AsyncIterator[StreamEvent]:
        for i, event in enumerate(self._events):
            if i in self._charts_after:  # a tool appends a chart before its output event
                self._deps.charts.append(self._charts_after[i])
            yield event
        if self._error:
            raise self._error
        self.is_complete = True

    def cancel(self) -> None:
        self.cancelled = True


@pytest.fixture
def run_with(monkeypatch: pytest.MonkeyPatch) -> Callable[[FakeRun], FakeRun]:
    def install(run: FakeRun) -> FakeRun:
        def run_streamed(agent: Any, input: list[TResponseInputItem], **kwargs: Any) -> FakeRun:
            run.input = input
            return run

        monkeypatch.setattr(streaming.Runner, "run_streamed", run_streamed)
        return run

    return install


async def _collect(store: FakeStore, deps: AgentDeps, question: str = "Q") -> list[AgentEvent]:
    return [e async for e in stream_agent_events(AGENT, store, question, deps, uuid4())]


@pytest.mark.anyio
async def test_completed_run_streams_events_and_saves_the_turn(
    make_deps: Callable[..., AgentDeps], run_with: Callable[[FakeRun], FakeRun]
) -> None:
    deps, store = make_deps(1), FakeStore()
    run_with(
        FakeRun(
            [
                response_created(),
                tool_called("render_chart", "График бэлдэж байна"),
                tool_output(),
                response_created(),
                delta("Хариу"),
            ],
            deps=deps,
            final_output="Хариу",
            charts_after={2: chart("Chart_1")},
        )
    )

    events = await _collect(store, deps)

    assert kinds(events) == ["status", "chart", "token", "completed"]
    assert events[0].text == "График бэлдэж байна"
    assert events[-1].text == "Хариу"
    [(_, record)] = store.saved
    assert record.outcome == "completed" and record.answer == "Хариу" and record.error is None
    assert record.tools_used == ["render_chart"]
    assert [c.id for c in record.charts] == ["Chart_1"]
    assert (record.model_calls, record.input_tokens, record.output_tokens) == (2, 100, 20)
    assert (record.user_id, record.permission, record.run_id) == (7, 1, events[0].run_id)


@pytest.mark.anyio
async def test_history_is_sent_before_the_question_with_chart_markers_replaced(
    make_deps: Callable[..., AgentDeps], run_with: Callable[[FakeRun], FakeRun]
) -> None:
    deps = make_deps(1)
    store = FakeStore([("Өмнөх", "Тайлан\n[[chart:Chart_1]]\nтөгсгөл")])
    run = run_with(FakeRun([], deps=deps))

    await _collect(store, deps, question="Шинэ")

    assert run.input == [
        {"role": "user", "content": "Өмнөх"},
        {"role": "assistant", "content": "Тайлан\n(a chart was shown here)\nтөгсгөл"},
        {"role": "user", "content": "Шинэ"},
    ]


@pytest.mark.anyio
async def test_failed_run_sends_a_user_message_and_records_the_error(
    make_deps: Callable[..., AgentDeps], run_with: Callable[[FakeRun], FakeRun]
) -> None:
    deps, store = make_deps(1), FakeStore()
    run = run_with(
        FakeRun(
            [response_created(), tool_called("run_query")],
            deps=deps,
            error=RuntimeError("boom"),
        )
    )

    events = await _collect(store, deps)

    assert kinds(events) == ["status", "failed"]
    assert events[-1].text == USER_ERR
    [(_, record)] = store.saved
    assert record.outcome == "failed" and record.answer is None
    assert record.error == "RuntimeError: boom"
    assert record.tools_used == ["run_query"]
    assert run.cancelled


@pytest.mark.anyio
async def test_consumer_stopping_early_saves_a_cancelled_turn(
    make_deps: Callable[..., AgentDeps], run_with: Callable[[FakeRun], FakeRun]
) -> None:
    deps, store = make_deps(1), FakeStore()
    run = run_with(FakeRun([response_created(), delta("a"), delta("b")], deps=deps))

    stream = stream_agent_events(AGENT, store, "Q", deps, uuid4())
    first = await anext(stream)
    await stream.aclose()  # what happens when the SSE client disconnects

    assert (first.kind, first.text) == ("token", "a")
    [(_, record)] = store.saved
    assert record.outcome == "cancelled" and record.answer is None
    assert run.cancelled
