from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Request, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field

from workhub_agent.deps import AgentDeps
from workhub_agent.settings import get_settings
from workhub_agent.runtime import open_runtime, Runtime
from workhub_agent.streaming import stream_agent_events
from workhub_agent.auth import InvalidToken, UserClaims, decode_token, create_token

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[dict[str, Runtime]]:
    async with open_runtime(get_settings()) as runtime:
        yield { "runtime": runtime }


app = FastAPI(title="Workhub agent", lifespan=lifespan)
bearer = HTTPBearer(bearerFormat="JWT", description="Shared-key signed token.")
CredentialsDeps = Annotated[HTTPAuthorizationCredentials, Depends(bearer)]

async def get_runtime(request: Request) -> Runtime:
    return request.state.runtime

RuntimeDeps = Annotated[Runtime, Depends(get_runtime)]

async def get_current_user(credentials: CredentialsDeps, runtime: RuntimeDeps) -> UserClaims:
    settings = runtime.settings
    try:
        return decode_token(
            credentials.credentials,
            settings.jwt_secret.get_secret_value(),
            require_exp=settings.jwt_require_exp,
        )
    except InvalidToken:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

UserDeps = Annotated[UserClaims, Depends(get_current_user)]

async def get_agent_deps(runtime: RuntimeDeps, user: UserDeps) -> AgentDeps:
    return runtime.deps_for(user)

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)

@app.post("/ask/stream", response_class=EventSourceResponse)
async def ask_stream(
    body: AskRequest,
    runtime: RuntimeDeps,
    deps: Annotated[AgentDeps, Depends(get_agent_deps)],
) -> AsyncIterable[ServerSentEvent]:
    async for event in stream_agent_events(runtime.agent, body.question, deps, runtime.settings.run_log_active):
        yield ServerSentEvent(data=event, event=event.kind)


@app.post("/token")
async def get_token(body: UserClaims, runtime: RuntimeDeps):
    return {
        "token": create_token(
            body,
            runtime.settings.jwt_secret.get_secret_value(),
        ),
    }

@app.get("/health")
async def health(request: Request) -> dict[str, str]:
    async with request.state.runtime.pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
    return { "status": "ok" }