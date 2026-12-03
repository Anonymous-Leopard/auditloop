"""Lifecycle hooks that mirror per-agent / per-tool events into the run log."""

from __future__ import annotations

from agents import Agent, RunHooks, Tool

from web_framework_expanded.run_registry import registry


class LoggingHooks(RunHooks):
    def __init__(self, run_id: str) -> None:
        self.run_id = run_id

    def _log(self, line: str) -> None:
        registry.append_log(self.run_id, line)

    async def on_agent_start(self, context, agent: Agent) -> None:
        self._log(f"[AGENT START] {agent.name}")

    async def on_agent_end(self, context, agent: Agent, output) -> None:
        self._log(f"[AGENT END]   {agent.name}")

    async def on_tool_start(self, context, agent: Agent, tool: Tool) -> None:
        self._log(f"  [TOOL CALL] {agent.name} -> {tool.name}")

    async def on_tool_end(self, context, agent: Agent, tool: Tool, result: str) -> None:
        run = registry.get(self.run_id)
        expert = run.expert_tool_names.get(tool.name) if run else None
        text = str(result)
        if expert and text.startswith("An error occurred while running the tool"):
            registry.record_expert_error(self.run_id, expert, text[:600])
            self._log(f"  [EXPERT FAILED] {expert}: {text[:300]}")
        result = text
        preview = result[:160].replace("\n", " ")
        if len(result) > 160:
            preview += "..."
        self._log(f"  [TOOL DONE] {tool.name} ({len(result)} chars): {preview}")
