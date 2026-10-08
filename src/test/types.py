import json
import asyncio

from dataclasses import dataclass
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

class Path[T]:
    def __init__(self, items: list[T]):
        self.items = items

    def get_items(self) -> list[T]:
        return self.items

@dataclass
class Coordinate:
    x: float
    y: float

    def json(self) -> str:
        return json.dumps({'x': self.x, 'y': self.y})


@asynccontextmanager
async def lifespan() -> AsyncGenerator[list[Path]]:
    print("Prepping lifespan.")
    await asyncio.sleep(1.0)

    # c1 = Coordinate(1.2, 3.1)
    # c2 = Coordinate(7.5, 9.0)
    # c3 = Coordinate(3.23, 8.2)

    # p = Path[Coordinate]([c1, c2, c3])
    p = Path[int]([1, 2, 3, 4])
    yield p.get_items()

    print("Cleanup lifespan.")
    await asyncio.sleep(1.0)
    print("Done.")


async def main():
    async with lifespan() as p:
        print("\nInside lifespan context body:")
        for c in p:
            print(f"Coordinate: {c}")
        print('Body done.\n')


asyncio.run(main())