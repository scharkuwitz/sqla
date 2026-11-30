import argparse
import asyncio
from uuid import UUID

from workhub_agent.agent.events import AgentEvent
from workhub_agent.agent.streaming import stream_agent_events
from workhub_agent.auth import UserClaims
from workhub_agent.runtime import open_runtime
from workhub_agent.settings import get_settings

DIM, RESET = "\033[2m", "\033[0m"

STATUS_LABELS: dict[str, str] = {
    "thinking": "💭 Дараагийн үйлдлээ төлөвлөж байна…",
    "database_search": "🗂️ Өгөгдлийн сангаас хайж байна…",
    "schema_lookup": "📋 Өгөгдлийн санг судалж байна…",
    "working": "⚙️ Боловсруулж байна…",
    "drafting_response": "📧 Хариултыг бэлтгэж байна…",
    "preparing_chart": "📊 График бэлтгэж байна…",
}


def render(event: AgentEvent) -> None:
    if event.kind == "chart" and event.chart:
        c = event.chart
        print(
            f"\n{DIM}📈 {c.id}: {c.type} '{c.title}' - {len(c.labels)} points, "
            f"series {[d.label for d in c.datasets]} ({c.source}){RESET}"
        )
    elif event.kind == "token":
        print(event.text, end="", flush=True)
    elif event.kind in STATUS_LABELS:
        print(f"\n{DIM}{STATUS_LABELS[event.kind]}{RESET}", flush=True)
    elif event.kind == "completed":
        print(f"\n\n✅ Амжилттай. Танд өөр асуух асуулт байна уу?\nRun={event.run_id}")
    elif event.kind == "failed":
        print(f"\n\n❌ {event.text} · run {event.run_id}")


async def main(user: UserClaims, conversation_id: UUID | None = None) -> None:
    async with open_runtime(get_settings()) as runtime:
        while question := input(">Та: "):
            if question.strip().lower == "exit":
                break
            if conversation_id is None:
                conversation_id = (await runtime.store.create(user)).id
                print(
                    f"{DIM}шинэ харилцан яриа үүсгэлээ {conversation_id} - дараагийн удаа --conversation дээр энэ ID-г явуул."
                )
            elif not await runtime.store.is_owner(conversation_id, user.user_id):
                raise SystemExit("Харилцан ярианы ID хүчингүй байна.")
            async for event in stream_agent_events(
                runtime.agent, runtime.store, question, runtime.deps_for(user), conversation_id
            ):
                render(event)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ask Workhub agent a question.")

    parser.add_argument("--user", type=int, default=18625)
    parser.add_argument("--company", type=int, default=20)
    parser.add_argument("--permission", type=int, choices=[1, 2, 3], default=3)
    parser.add_argument("--conversation", type=UUID, default=None)

    args = parser.parse_args()

    user = UserClaims(user_id=args.user, company_id=args.company, permission=args.permission)

    asyncio.run(main(user, args.conversation))
