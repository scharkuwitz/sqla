from agents import Agent, ModelSettings, RunContextWrapper, set_default_openai_key
from openai.types.shared import Reasoning

from workhub_agent.agent.context import AgentDeps
from workhub_agent.agent.prompt import (
    fill,
    load_template,
    run_values,
    static_values,
)
from workhub_agent.agent.tools import ALL_TOOLS
from workhub_agent.data.config import DatabaseConfig
from workhub_agent.settings import Settings


def configure_openai(settings: Settings) -> None:
    set_default_openai_key(settings.openai_api_key.get_secret_value())


def build_agent(
    settings: Settings, db_config: DatabaseConfig, schema_text: str
) -> Agent[AgentDeps]:
    template = load_template(settings.prompt_path)
    # Fixed for the process; the per-run values are filled in `instructions` below.
    fixed = fill(template, static_values(settings, db_config.global_notes, schema_text))

    def instructions(ctx: RunContextWrapper[AgentDeps], agent: Agent[AgentDeps]) -> str:
        deps = ctx.context
        filters = deps.db_config.filters_for(deps.user)
        return fill(fixed, run_values(settings, deps.user, filters))

    summary = None if settings.reasoning_summary == "none" else settings.reasoning_summary
    return Agent[AgentDeps](
        name="Workhub analyst agent",
        instructions=instructions,
        model=settings.agent_model,
        model_settings=ModelSettings(
            reasoning=Reasoning(effort=settings.reasoning_effort, summary=summary)
        ),
        tools=ALL_TOOLS,
    )
