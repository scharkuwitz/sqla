import os
import asyncio

from uuid import uuid4
from dataclasses import dataclass
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from workhub_agent.events import STATUS_FOR_TOOL
from workhub_agent.streaming import _Emitter, _field

from agents import (
    RunContextWrapper, Runner, 
    set_default_openai_key, Agent,
    function_tool
)

from dotenv import load_dotenv

_ = load_dotenv()

from typing import Literal

from pydantic import BaseModel, Field
class Dashboard(BaseModel):
    type: Literal["table", "line"] = "table"
    data: dict[str, list] = Field(default_factory=dict)


@dataclass
class AgentDeps:
    user_id: int
    permissions: list[int]


@function_tool
async def get_weather(ctx: RunContextWrapper[AgentDeps], location: str) -> str:
    """Use this function upon learning user's location.
    Args:
        location (str): user location string upon learning from `get_location`.
    """
    permissions = ctx.context.permissions # [1, 13]
    # print(f"`get_weather` функцийг дараах контексттэй дуудлаа: {ctx.context}")
    if 1 in permissions:
        if location.strip().lower() == 'ulaanbaatar':
            return f"It's sunny in {location} at 31 celcius degree and 15% humidity."
        else:
            return f"It's snowy in {location} at -14 celcius degree and 9% precipitation."
    else:
        return "PermissionError: Sorry you don't have a permission to use this tool."

@function_tool
async def get_location(ctx: RunContextWrapper[AgentDeps]) -> str:
    """Use this function to learn the current user's location.
    If user info isn't provided in run context, it will raise an error.
    """
    context = ctx.context
    user_id = context.user_id

    # print(f"`get_location` функцийг дараах контексттэй дуудлаа: {context}")
    
    if user_id is None:
        return "ValueError: No user id is provided. " \
        "Halt the agentic run at once and retrieve user id."

    if user_id == 18625:
        return "ulaanbaatar"

    return "sukhbaatar"

async def main():
    instructions = "You are a weather agent. Use your tools at " \
    "disposal to find user location and get weather. Always speak in Mongolian" \
    "as your audience is Mongolian. Translate English responses from your tools " \
    "as well."
    
    set_default_openai_key(os.getenv("OPENAI_API_KEY"))

    agent = Agent[AgentDeps](
        name="weather-agent",
        instructions=instructions,
        model="gpt-4.1",
        tools=[get_location, get_weather]
    )

    dep1 = AgentDeps(
        user_id=18627,
        permissions=[1]
    )

    result = Runner.run_streamed(
        agent, 
        "Гадаа цаг агаар ямар байна", 
        context=dep1
    )

    sample_data = Dashboard(type="line", data={"columns": ["company", "employee", "late_days"], "data": [[20, 13, 5], [20, 13, 5], [20, 13, 5]]})

    emitter = _Emitter("trace-id-001")

    async for event in result.stream_events():
        if event.type == "raw_response_event":
            kind = event.data.type
            if kind == "response.output_text.delta":
                if change := emitter.status_change("drafting_response"):
                    print(change.model_dump_json())
                    
                print(emitter.event("token", text=str(event.data.delta)).model_dump_json())
    
            elif kind == "response.created":
                if change := emitter.status_change("thinking"):
                    print(change.model_dump_json())
    
        elif event.type == "run_item_stream_event" and event.name == "tool_called":
            raw = event.item.raw_item
            tool = str(_field(raw, "name") or _field(raw, "type"))
            status = STATUS_FOR_TOOL.get(tool, "working")
            if change := emitter.status_change(status):
                print(change.model_dump_json())

    print(emitter.event("payload", sample_data.model_dump_json()))
    print(emitter.event("completed", result.final_output).model_dump_json())



asyncio.run(main())