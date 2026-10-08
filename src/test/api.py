import asyncio

from fastapi import FastAPI, Depends, Request
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator
from dataclasses import dataclass

from typing import Annotated

@dataclass
class T:
    x: float
    y: float

    def coordinates(self) -> tuple:
        return (self.x, self.y)

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[dict[str, T]]:
    coordinates = T(x=5.9, y=-12.1)
    yield {
        "coordinates" : coordinates,
        "secret": "USE USER ID BRO",
        "user_id": 175 
    }

async def get_coordinates(request: Request) -> T:
    return request.state.coordinates

async def get_user_id(request: Request) -> int:
    return request.state.user_id

CoordDep = Annotated[T, Depends(get_coordinates)]
UserDep = Annotated[int, Depends(get_user_id)]

app = FastAPI(title="Test agent", lifespan=lifespan)

@app.get("/")
async def root(request: Request, coord: CoordDep, user_id: UserDep):
    return {
        "coordinates": coord,
        "user": user_id
    }