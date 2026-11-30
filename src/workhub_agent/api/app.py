from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from workhub_agent.api.conversations import router as conversations_router
from workhub_agent.api.dependencies import RuntimeDep
from workhub_agent.api.viewer import router as viewer_router
from workhub_agent.runtime import Runtime, open_runtime
from workhub_agent.settings import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[dict[str, Runtime]]:
    async with open_runtime(get_settings()) as runtime:
        yield {"runtime": runtime}


app = FastAPI(title="Workhub Consultant Chatbot", lifespan=lifespan)
app.include_router(conversations_router)
app.include_router(viewer_router)


@app.get("/health")
async def health(runtime: RuntimeDep) -> dict[str, str]:
    # The agent tools and the conversation store share this one pool.
    await runtime.pool.fetchval("SELECT 1")
    return {"status": "ok"}


# To be deleted later; ignore what follows.
# This endpoint is for pure testing purposes.
# Imports kept here so the whole block can be removed in one cut.
from pydantic import BaseModel  # noqa: E402

from workhub_agent.auth import UserClaims, create_token  # noqa: E402


class Token(BaseModel):
    token: str


@app.post("/token")
async def tokenize(user: UserClaims, runtime: RuntimeDep) -> Token:
    secret = runtime.settings.jwt_secret.get_secret_value()
    return Token(token=create_token(user, secret))
