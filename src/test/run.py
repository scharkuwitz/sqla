import asyncio
import sys

import argparse
from agents import Runner

from workhub_agent.agent import build_agent, configure_openai
from workhub_agent.config import load_database_config
from workhub_agent.db import open_pool
from workhub_agent.deps import AgentDeps
from workhub_agent.settings import get_settings
from workhub_agent.schema import load_schema_text

parser = argparse.ArgumentParser()
parser.add_argument("-u", "--user-id", type=int, default=1, help="User ID to test.")
parser.add_argument("-q", "--question", type=str, help="Your query to submit.")

async def main(user_id: int, question: str) -> None:

    settings = get_settings()
    configure_openai(settings)
    db_config = load_database_config(settings.schema_config_path)

    async with open_pool(settings) as pool:
        schema = await load_schema_text(pool, db_config)
        deps = AgentDeps(pool, db_config, settings, user_id)
        agent = build_agent(settings, db_config, schema)
        result = await Runner.run(agent, question, context=deps, max_turns=settings.max_turns)

    print("Items produced during run.")
    for item in result.new_items:
        print("-", item.type)
    print("\nFinal response:")
    print(result.final_output)

if __name__ == "__main__":
    args = parser.parse_args()
    
    q = args.question
    u = args.user_id
    print(f"Running parameters. {u}: `{q}`)")
    asyncio.run(main(u, q))