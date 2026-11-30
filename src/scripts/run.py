import argparse
import asyncio

from agents import Runner

from workhub_agent.agent.builder import build_agent, configure_openai
from workhub_agent.agent.context import AgentDeps
from workhub_agent.auth import UserClaims
from workhub_agent.data.config import load_database_config
from workhub_agent.data.db import open_pool
from workhub_agent.data.schema import load_schema_text
from workhub_agent.settings import get_settings

parser = argparse.ArgumentParser()
parser.add_argument("-u", "--user", type=int, default=1, help="User ID to test.")
parser.add_argument("-p", "--permission", type=int, choices=[1, 2, 3])
parser.add_argument("-c", "--company", type=int, default=1)
parser.add_argument("-q", "--question", type=str, help="Your query to submit.")


async def main(user: UserClaims, question: str) -> None:

    settings = get_settings()
    configure_openai(settings)
    db_config = load_database_config(settings.schema_config_path)

    async with open_pool(settings) as pool:
        schema = await load_schema_text(pool, db_config)
        deps = AgentDeps(pool, db_config, settings, user)
        agent = build_agent(settings, db_config, schema)
        result = await Runner.run(agent, question, context=deps, max_turns=settings.max_turns)

    print("Items produced during run.")
    for item in result.new_items:
        print("-", item.type)
    print("\nFinal response:")
    print(result.final_output)


if __name__ == "__main__":
    args = parser.parse_args()

    u = UserClaims(
        user_id=int(args.user),
        company_id=int(args.company),
        permission=args.permission,
    )
    q = args.question

    print(f"User credentials: {u.model_dump_json()}")
    print(f"> {q}")

    asyncio.run(main(u, q))
