import os
import asyncio

from dataclasses import dataclass
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from agents import (
    RunContextWrapper, Runner, 
    set_default_openai_key, Agent,
    function_tool
)

from dotenv import load_dotenv

_ = load_dotenv()

from typing import Literal

@dataclass
class AgentDeps:
    user_id: int
    permissions: Literal["employee", "supervisor"]


@function_tool
async def get_weather(ctx: RunContextWrapper[AgentDeps], location: str) -> str:
    """Use this function upon learning user's location.
    Args:
        location (str): user location string upon learning from `get_location`.
    """
    permissions = ctx.context.permissions # [1, 13]
    print(f"`get_weather` функцийг дараах контексттэй дуудлаа: {ctx.context}")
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

    print(f"`get_location` функцийг дараах контексттэй дуудлаа: {context}")
    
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

    # dep1 = AgentDeps(
    #     user_id=18625,
    #     permissions=[1, 14]
    # )

    # run1 = await Runner.run(agent, "Гадаа цаг агаар ямар байна", context=dep1)
    # print(f"Run 1: {run1}\n\n")

    dep2 = AgentDeps(
        user_id=387482934982,
        permissions=[14]
    )
    run2 = await Runner.run(agent, "Гадаа цаг агаар ямар байна", context=dep2)
    print(f"Run 2: {run2}")

asyncio.run(main())