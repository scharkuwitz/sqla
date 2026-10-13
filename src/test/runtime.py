import asyncio
from workhub_agent.settings import get_settings
from workhub_agent.runtime import open_runtime
from workhub_agent.store import Conversation, Turn, TurnRecord
from workhub_agent.auth import UserClaims

async def main():
    async with open_runtime(get_settings()) as runtime:
        store = runtime.store
        await store.ensure_schema()
        print(f"> ensured agent schema and tables exist...")

        u = UserClaims(user_id=1, company_id=20, permission=3)
        conv: Conversation = await store.create(u)

        print(f"Conversation created:\n{conv.id}")

        records = [
            TurnRecord(
                run_id="runid-1",
                user_id=u.user_id,
                permission=u.permission,
                question="Wassup nigga",
                answer="Nothing nigga",
                outcome="completed",
                error=None,
                tools_used=[],
                model_calls=0,
                input_tokens=10,
                output_tokens=20,
                duration_ms=12,
                worker_pid=1,
            ),            
            TurnRecord(
                run_id="runid-2",
                user_id=u.user_id,
                permission=u.permission,
                question="Wassup nigga 2",
                answer="Nothing nigga 2",
                outcome="completed",
                error=None,
                tools_used=[],
                model_calls=0,
                input_tokens=40,
                output_tokens=20,
                duration_ms=1,
                worker_pid=2,
            ),            
            TurnRecord(
                run_id="runid-3",
                user_id=u.user_id,
                permission=u.permission,
                question="Wassup nigga 3",
                answer="Nothing nigga 3",
                outcome="cancelled",
                error=None,
                tools_used=[],
                model_calls=0,
                input_tokens=20,
                output_tokens=10,
                duration_ms=2,
                worker_pid=3,
            ),
        ]

        print(f"Inserting records into {conv.id}")
        for record in records:
            await store.save_turn(conv.id, record)

        print(f"Saved successfully.")
        print(f"Picking {conv.id} history:")
        history: list[tuple[str, str]] = await store.history(conv.id, 100)
        print(f"History: {history}")

        print(f"Conversation list for {u.user_id}:")
        conversations = await store.list_for(u.user_id, 20)
        print(conversations)

        print(f"Fetching Turn entities for {conv.id}:")
        turnRecords = await store.turns(conv.id)
        for record in turnRecords:
            print(record.model_dump_json())
        print(f"Tests done.")
        

if __name__ == "__main__":
    asyncio.run(main())