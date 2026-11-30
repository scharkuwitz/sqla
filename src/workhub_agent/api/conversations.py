from collections.abc import AsyncIterable

from fastapi import APIRouter, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field

from workhub_agent.agent.streaming import stream_agent_events
from workhub_agent.api.dependencies import AgentDepsDep, OwnedConversationId, RuntimeDep, UserDep
from workhub_agent.store.conversations import Conversation, Turn

router = APIRouter(prefix="/conversations", tags=["conversations"])


class NewConversation(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


@router.post("")
async def create_conversation(
    user: UserDep, runtime: RuntimeDep, body: NewConversation | None = None
) -> Conversation:
    return await runtime.store.create(user, body.title if body else None)


@router.get("")
async def list_conversations(user: UserDep, runtime: RuntimeDep) -> list[Conversation]:
    return await runtime.store.list_for(
        user.user_id, limit=runtime.settings.conversation_list_limit
    )


@router.get("/{conversation_id}/turns")
async def list_turns(runtime: RuntimeDep, conversation_id: OwnedConversationId) -> list[Turn]:
    return await runtime.store.turns(conversation_id, limit=runtime.settings.turn_list_limit)


@router.post("/{conversation_id}/ask", response_class=EventSourceResponse)
async def ask(
    conversation_id: OwnedConversationId,
    body: AskRequest,
    runtime: RuntimeDep,
    deps: AgentDepsDep,
) -> AsyncIterable[ServerSentEvent]:
    events = stream_agent_events(runtime.agent, runtime.store, body.question, deps, conversation_id)
    async for event in events:
        yield ServerSentEvent(data=event, event=event.kind)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: OwnedConversationId, runtime: RuntimeDep) -> None:
    await runtime.store.soft_delete(conversation_id)
