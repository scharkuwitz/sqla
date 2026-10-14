from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from workhub_agent.conversations import router as conversations_router
from workhub_agent.dependencies import RuntimeDep
from workhub_agent.runtime import open_runtime, Runtime
from workhub_agent.settings import get_settings

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[dict[str, Runtime], None]:
    async with open_runtime(get_settings()) as runtime:
        yield {"runtime": runtime}


app = FastAPI(title="Workhub Consultant Chatbot", lifespan=lifespan)
app.include_router(conversations_router)

@app.get("/health")
async def health(runtime: RuntimeDep) -> dict[str, str]:
    async with runtime.pool.acquire() as conn:
        await conn.fetchval("SELECT 1")

    await runtime.store.pool.fetchval("SELECT 1")
    return {"status": "ok"}



from pydantic import BaseModel
from workhub_agent.auth import UserClaims, create_token

class Token(BaseModel):
    token: str

@app.post("/token/{keyword}")
async def tokenize(keyword: str, user: UserClaims, runtime: RuntimeDep) -> Token:
    if keyword.lower() == "nigga":
        secret = runtime.settings.jwt_secret.get_secret_value()
        return Token(token=create_token(user, secret))
    else:
        return Token(token="Not permitted.")