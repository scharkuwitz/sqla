from workhub_agent.settings import get_settings
from workhub_agent.auth import decode_token, UserClaims

from collections.abc import AsyncGenerator

import asyncio
import random

choices = [0.2, 0.8, 1.5, 3.2, 2.1, 0.5]

async def stream_tokens(n: int) -> AsyncGenerator[dict[str, str | int], None]:
    for i in range(n):
        await asyncio.sleep(random.choice(choices))
        yield {"type": "int", "data": i}

async def main():
    async for t in stream_tokens(10):
        print(t)
    

if __name__ == "__main__":
    asyncio.run(main())