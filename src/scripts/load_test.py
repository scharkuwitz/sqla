import argparse
import asyncio
import json
import time
from collections import Counter

import asyncpg
import httpx

from workhub_agent.auth import UserClaims, create_token
from workhub_agent.settings import get_settings

DEFAULT_QUESTION = "department болон purchase_order tables хэдэн мөртэй вэ? Хоёр тоогоор хариул."

async def one_user(client: httpx.AsyncClient, url: str, headers: dict, question:str, start: asyncio.Event):
    # tasks assembled here, and go at once.
    await start.wait()
    run_id, final = None, "no_final_event"

    try:
        created = await client.post(f"{url}/conversations", headers=headers, json={})
        created.raise_for_status()
        conversation_id = created.json()["id"]
        async with client.stream(
            "POST", f"{url}/conversations/{conversation_id}/ask", json={"question": question}, headers=headers
        ) as response:
            if response.status_code != 200:
                return {"run_id": None, "final": f"http_{response.status_code}"}
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    event = json.loads(line.removeprefix("data: "))
                    run_id = event["run_id"]
                    if event["kind"] in ("completed", "failed"):
                        final = event["kind"]

    except httpx.HTTPError as err:
        final = f"client_error:{type(err).__name__}"

    return {"run_id": run_id, "final": final}


async def verify(run_ids: list[str]) -> bool:
    conn = await asyncpg.connect(get_settings().database_url.get_secret_value())
    try:
        rows = await conn.fetch(
            "SELECT run_id, outcome, worker_pid, answer FROM agent.turns WHERE run_id = ANY($1::text[])",
            run_ids,
        )
    finally:
        await conn.close()
    missing = set(run_ids) - {row["run_id"] for row in rows}
    print(f"логт бүртгэгдсэн хувь (0-1)       : {len(rows)} / {len(run_ids)}")
    print(f"үр дүн              : {dict(Counter(row['outcome'] for row in rows))}")
    print(f"серверийн ажилласан процесс   : {len({row['worker_pid'] for row in rows})}")
    print(f"Гаралтын ялгаатай мессеж      : {dict(Counter(row['answer'] for row in rows))}")
    return not missing

async def main(args: argparse.Namespace) -> None:
    secret = get_settings().jwt_secret.get_secret_value()
    claims = UserClaims(user_id=args.user, company_id=args.company, permission=args.permission)
    headers = { "Authorization": f"Bearer {create_token(claims, secret)}" }

    start = asyncio.Event()
    limits = httpx.Limits(max_connections=args.requests)
    async with httpx.AsyncClient(limits=limits, timeout=httpx.Timeout(10.0, read=300.0)) as client:
        tasks = [
            asyncio.create_task(
                one_user(
                    client, 
                    args.url, 
                    headers, 
                    args.question, 
                    start
                )
            ) for _ in range(args.requests)
        ]
        await asyncio.sleep(0.5)
        t0 = time.perf_counter()
        start.set()
        results = await asyncio.gather(*tasks)

    print(f"{args.requests} харилцан яриа боловсруулалт: {time.perf_counter() - t0:.1f} секунд")
    print(f"Боловсруулалтын үр дүн: {dict(Counter(r['final'] for r in results))}")
    run_ids = [r["run_id"] for r in results if r["run_id"]]
    without_id = len(results) - len(run_ids)
    print(f"run_id байхгүй үр дүн: {without_id}")
    passed = await verify(run_ids) and without_id == 0
    print(f"ТЕСТ ДАВСАН ✅" if passed else "ТЕСТ ДАВААГҮЙ ❌")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--user", type=int, default=18625)
    parser.add_argument("--company", type=int, default=20)
    parser.add_argument("--permission", type=int, choices=[1, 2, 3], default=3)
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    asyncio.run(main(parser.parse_args()))