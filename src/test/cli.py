import argparse
import asyncio

from workhub_agent.events import AgentEvent
from workhub_agent.runtime import open_runtime
from workhub_agent.settings import get_settings
from workhub_agent.streaming import stream_agent_events

DIM, RESET = "\033[2m", "\033[0m"

STATUS_LABELS: dict[str, str] = {
    "thinking": "💭 Дараагийн үйлдлээ төлөвлөж байна…",
    "database_search": "🗂️ Өгөгдлийн сангаас хайж байна…",
    "schema_lookup": "📋 Өгөгдлийн санг судалж байна…",
    "working": "⚙️ Боловсруулж байна…",
    "drafting_response": "📧 Хариултыг бэлтгэж байна…",
}

def render(event: AgentEvent) -> None:
    if event.kind == "token":
        print(event.text, end="", flush=True)
    elif event.kind in STATUS_LABELS:
        print(f"\n{DIM}{STATUS_LABELS[event.kind]}{RESET}", flush=True)
    elif event.kind == "completed":
        print(f"\n\n✅ Амжилттай. Танд өөр асуух асуулт байна уу?\nRun={event.run_id}")
    elif event.kind == "failed":
        print(f"\n\n❌ {event.text} · run {event.run_id}")

async def main(question: str, user_id: int | None) -> None:
    async with open_runtime(get_settings()) as runtime:
        async for event in stream_agent_events(runtime.agent, question, runtime.deps_for(user_id)):
            render(event)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ask Workhub agent a question.")
    parser.add_argument("--user", type=int, default=1234)
    args = parser.parse_args()

    question = input("> ")

    asyncio.run(main(question, args.user))