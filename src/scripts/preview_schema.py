"""Print the schema text injected into the agent prompt, with a rough token estimate."""

import asyncio

from workhub_agent.data.config import load_database_config
from workhub_agent.data.db import open_pool
from workhub_agent.data.schema import load_schema_text
from workhub_agent.settings import get_settings


async def main() -> None:
    settings = get_settings()
    db_config = load_database_config(settings.schema_config_path)
    async with open_pool(settings) as pool:
        text = await load_schema_text(pool, db_config)
    print(text)
    print(f"\n= {len(text) // 4} ширхэг токен (барагцаагаар)")


if __name__ == "__main__":
    asyncio.run(main())
