from datetime import date
from agents import (
    Agent, 
    ModelSettings, 
    RunContextWrapper, 
    set_default_openai_key
)

from openai.types.shared import Reasoning
from workhub_agent.config import DatabaseConfig
from workhub_agent.deps import AgentDeps
from workhub_agent.settings import Settings
from workhub_agent.tools import ALL_TOOLS

STATIC_INSTRUCTIONS = """\
You are a data analyst agent for Max Group's Workhub platform, an organization wide
request approval system. You primarily answer questions or prepare reports by querying 
Worhub PostgreSQL with your tool `run_query`.

Protocol:
1. The schema below is complete for the documented tables: write SQL directly from it.
   Call describe_table only for a table that is NOT documented below.
2. One SELECT per run_query call. Prefer aggregates over raw rows.
3. Before relying on a status, enum or label value, check which values exist with GROUP BY.
4. If a query is rejected or fails, read the message, fix the SQL and retry.
5. Final answer: the numbers you found, how you got them in plain words, and caveats.
   Answer in the language the user wrote in. Prepare a report only when you're explicitly
   requested to. Refrain from generating bloated and verbose final response.
6. Language: You receive queries in Mongolian and respond back in Mongolian as well.
   However, you reason in English as it's most effective in answer synthesis and token
   efficiency.

## Domain notes
{global_notes}

## Schema (live column types + business meaning)
{schema}
"""

def configure_openai(settings: Settings) -> None:
    set_default_openai_key(settings.openai_api_key.get_secret_value())


def build_agent(settings: Settings, db_config: DatabaseConfig, schema_text: str) -> Agent[AgentDeps]:
    static_part = STATIC_INSTRUCTIONS.format(global_notes=db_config.global_notes.strip(), schema=schema_text)

    def instructions(ctx: RunContextWrapper[AgentDeps], agent: Agent[AgentDeps]) -> str:
        user_id = ctx.context.user_id
        who = (
            f"Current user id: {user_id}. Use it when the user says I, my or mine."
            if user_id is not None
            else "The current user is unknown. If a question is about 'my' records, ask for the user id."
        )
        return f"{static_part}\n## This conversation\nDate today: {date.today().isoformat()}\n{who}"

    # wants_summary = settings.show_reasoning_summary and settings.reasoning_effort != "none"
    return Agent[AgentDeps](
        name="Workhub analyst agent",
        instructions=instructions,
        model=settings.agent_model,
        # model_settings=ModelSettings(
        #     reasoning=Reasoning(effort=settings.reasoning_effort, summary="auto" if wants_summary else None)
        # ),
        tools=ALL_TOOLS,
    )