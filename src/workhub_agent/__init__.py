from workhub_agent.settings import get_settings

import json
import asyncio
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from dataclasses import dataclass

C = tuple[float, float, float]

@dataclass
class A:
    x: float
    y: float
    z: float

    def to_json(self) -> str:
        return json.dumps(
            {
                "x": self.x, 
                "y": self.y,
                "z": self.z,    
            })

    def get(self) -> C:
        return (self.x, self.y, self.z)

@asynccontextmanager
async def open_acm(settings: dict[str, str]) -> AsyncGenerator[A]:
    print(f"Setup initiating: {settings}")
    await asyncio.sleep(0.5)
    print(f"Setup done yielding control back")
    yield A(x=1, y=2.3, z=-0.2)
    print(f"Cleanup starts.")
    await asyncio.sleep(0.5)
    print(f"Cleanup done.")
    
async def f():
    settings = {
        "model": "type-c",
        "context": "present"
    }

    async with open_acm(settings) as coord:
        print(f"\n\nBody starting.")
        print(f"Yielded: {coord.get()}\n\n")
        print(coord.to_json())

def main():
    asyncio.run(f())