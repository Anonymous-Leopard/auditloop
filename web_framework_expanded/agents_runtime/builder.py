"""Build the agents of a review from the Setup page's settings.

- Each domain expert gets the context tools (scenario and documents) and
  save_agent_output.
- Each human expert is reached through a relay agent with its own
  ask_human_<name> tool.
- The Orchestrator gets the context tools, get_all_agent_outputs and one tool
  per expert.

The framework agents (Orchestrator, Path Generation, Recommendations) always
use FRAMEWORK_MODEL with FRAMEWORK_REASONING. Each expert uses its own model
and reasoning level, checked against config.MODEL_CATALOG.
"""

from __future__ import annotations

import re

from agents import Agent, ModelSettings
from openai.types.shared import Reasoning

from web_framework_expanded.config import (
    DEFAULT_MODEL,
    DEFAULT_REASONING,
    FRAMEWORK_MODEL,
    FRAMEWORK_REASONING,
    REASONING_CAPABLE_MODELS,
)
from web_framework_expanded.prompts.domain_expert_template import render_domain_expert_prompt
from web_framework_expanded.prompts.human_expert_template import render_human_expert_prompt
from web_framework_expanded.prompts.orchestrator_template import render_orchestrator_prompt
from web_framework_expanded.prompts.path_generation_template import PATH_GENERATION_PROMPT
from web_framework_expanded.prompts.recommendations_template import RECOMMENDATIONS_PROMPT
from web_framework_expanded.schemas.output import OrchestratorOutput
from web_framework_expanded.schemas.paths import PathGenerationResult
from web_framework_expanded.schemas.recommendations import RecommendationResult
from web_framework_expanded.tools.human_tools import make_human_tool, slugify
from web_framework_expanded.tools.scenario_tools import (
    get_all_agent_outputs,
    list_context_documents,
    read_assessment_scenario,
    read_context_chunk,
    read_context_document,
    read_enriched_output,
    read_paths_output,
    read_system_being_analyzed,
    search_context_documents,
    save_agent_output,
    save_paths_output,
    save_recommendations_output,
    current_run_id,
)
from web_framework_expanded.run_registry import registry
from web_framework_expanded import rag  # RAG hook (optional package)


MAX_TOOL_DESCRIPTION = 1024

# Tools every agent gets for reading the scenario and the context packet.
_CONTEXT_TOOLS = [
    read_assessment_scenario,
    list_context_documents,
    read_context_document,
    read_context_chunk,
    search_context_documents,
]


def _current_run():
    try:
        return registry.get(current_run_id.get())
    except LookupError:
        return None


def _context_tools(kind: str, agent_name: str) -> list:
    """The context tools for one agent. With RAG on, the capped
    `search_documents` replaces the lexical `search_context_documents`."""
    search = rag.search_tool_for(_current_run(), kind, agent_name)  # RAG hook
    if search is None:
        return list(_CONTEXT_TOOLS)
    return [t for t in _CONTEXT_TOOLS if t is not search_context_documents] + [search]


def _instr(text: str, kind: str) -> str:
    return text + rag.prompt_rules(_current_run(), kind)  # RAG hook


def _make_model_settings(model: str, reasoning_effort: str | None) -> ModelSettings:
    """Return ModelSettings configured for the model. Reasoning models get
    a Reasoning block; non-reasoning models (e.g. gpt-4.1), or an effort of
    None, get no reasoning setting at all."""
    if model in REASONING_CAPABLE_MODELS and reasoning_effort:
        return ModelSettings(
            # "auto" works for every model in the catalog ("concise" does not:
            # o3 accepts only "detailed" or "auto").
            reasoning=Reasoning(effort=reasoning_effort, summary="auto")
        )
    return ModelSettings()


def _framework_model_settings() -> ModelSettings:
    return _make_model_settings(FRAMEWORK_MODEL, FRAMEWORK_REASONING)


def _safe_tool_name(name: str, suffix: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower() or "expert"
    return f"{base}_{suffix}"


def _clean_tool_description(text: str, fallback: str) -> str:
    text = (text or "").strip()
    if not text:
        text = fallback.strip()
    return text[:MAX_TOOL_DESCRIPTION]


# ---------------------------------------------------------------------------
# Experts (model and reasoning chosen on the Setup page)
# ---------------------------------------------------------------------------


def build_domain_expert(
    name: str,
    responsibilities: str,
    tool_description: str,
    model: str = DEFAULT_MODEL,
    reasoning: str | None = DEFAULT_REASONING,
    run_config=None,
):
    """Build an LLM domain expert and return (agent_tool, tool_name).

    `run_config` is handed to the nested run (the SDK does not inherit the
    Orchestrator's), so the expert uses the run's own OpenAI key."""
    agent = Agent(
        name=name,
        instructions=_instr(render_domain_expert_prompt(name, responsibilities), "domain_expert"),
        model=model,
        model_settings=_make_model_settings(model, reasoning),
        tools=[*_context_tools("domain_expert", name), save_agent_output],
    )
    tool_name = _safe_tool_name(name, "review")
    description = _clean_tool_description(tool_description, fallback=responsibilities or name)
    return agent.as_tool(tool_name=tool_name, tool_description=description,
                         run_config=run_config), tool_name


def build_human_expert(
    name: str,
    role: str,
    tool_description: str,
    model: str = DEFAULT_MODEL,
    reasoning: str | None = DEFAULT_REASONING,
    run_config=None,
):
    """Build the relay agent for a human expert; return (agent_tool, tool_name).

    The relay is a small LLM agent (on the expert's chosen model) whose only
    job is to put the question to the human through `ask_human_<name>` and
    report back what they said.
    """
    ask_tool = make_human_tool(name, role)
    ask_tool_name = f"ask_human_{slugify(name)}"

    agent = Agent(
        name=name,
        instructions=_instr(render_human_expert_prompt(name, role, ask_tool_name), "human_expert_relay"),
        model=model,
        model_settings=_make_model_settings(model, reasoning),
        tools=[*_context_tools("human_expert_relay", name), ask_tool, save_agent_output],
    )
    tool_name = _safe_tool_name(name, "human")
    description = _clean_tool_description(tool_description, fallback=f"Human expert: {role}")
    return agent.as_tool(tool_name=tool_name, tool_description=description,
                         run_config=run_config), tool_name


# ---------------------------------------------------------------------------
# Framework agents (always FRAMEWORK_MODEL with FRAMEWORK_REASONING)
# ---------------------------------------------------------------------------


def build_orchestrator(experts_meta: list[dict], expert_tools: list):
    instructions = render_orchestrator_prompt(experts_meta)
    return Agent(
        name="Orchestrator",
        instructions=_instr(instructions, "orchestrator"),
        model=FRAMEWORK_MODEL,
        model_settings=_framework_model_settings(),
        tools=[
            *_context_tools("orchestrator", "Orchestrator"),
            read_system_being_analyzed,
            get_all_agent_outputs,
            *expert_tools,
        ],
        output_type=OrchestratorOutput,
    )


def build_path_generation_agent():
    return Agent(
        name="Path Generation Agent",
        instructions=_instr(PATH_GENERATION_PROMPT, "path_generation"),
        model=FRAMEWORK_MODEL,
        model_settings=_framework_model_settings(),
        tools=[
            read_enriched_output,
            *_context_tools("path_generation", "Path Generation Agent"),
            read_system_being_analyzed,
            save_paths_output,
        ],
        output_type=PathGenerationResult,
    )


def build_recommendations_agent():
    return Agent(
        name="Recommendations Agent",
        instructions=_instr(RECOMMENDATIONS_PROMPT, "recommendations"),
        model=FRAMEWORK_MODEL,
        model_settings=_framework_model_settings(),
        tools=[
            read_paths_output,
            *_context_tools("recommendations", "Recommendations Agent"),
            read_system_being_analyzed,
            save_recommendations_output,
        ],
        output_type=RecommendationResult,
    )
