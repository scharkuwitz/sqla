from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from workhub_agent.auth import UserClaims, InvalidToken, decode_token
from workhub_agent.deps import AgentDeps
from workhub_agent.runtime import Runtime

bearer = HTTPBearer(bearerFormat="JWT")

async def get_runtime(request: Request) -> Runtime:
    return request.state.runtime

RuntimeDep = Annotated[Runtime, Depends(get_runtime)]

async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)],
    runtime: RuntimeDep,
) -> UserClaims:
    settings = runtime.settings
    try:
        return decode_token(
            credentials.credentials,
            secret=settings.jwt_secret.get_secret_value(),
            require_exp=settings.jwt_require_exp,
        )
    except InvalidToken:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token. Regenerate one.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

UserDep = Annotated[UserClaims, Depends(get_current_user)]


async def get_agent_deps(runtime: RuntimeDep, user: UserDep) -> AgentDeps:
    return runtime.deps_for(user)

AgentDepsDep = Annotated[AgentDeps, Depends(get_agent_deps)]

async def get_owned_conversation(conversation_id: UUID, runtime: RuntimeDep, user: UserDep) -> UUID:
    is_owner = await runtime.store.is_owner(conversation_id, user.user_id)
    if not is_owner:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found."
        )
    return conversation_id

OwnedConversationId = Annotated[UUID, Depends(get_owned_conversation)]