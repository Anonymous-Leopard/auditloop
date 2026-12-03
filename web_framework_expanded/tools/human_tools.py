"""Human-in-the-loop tool factory.

Each human expert needs a uniquely-named `ask_human_<slug>` tool so the
orchestrator can distinguish between them. We use the `name_override` kwarg
on `function_tool` (verified to exist in openai-agents==0.8.1) rather than
mutating `__name__`.

When the tool is invoked it parks the worker thread on a threading.Event
managed by the RunRegistry, switching the run state to `awaiting_human`.
The Flask `/run/<id>/human_answer` route flips the event and returns the
answer string to the calling agent.
"""

from __future__ import annotations

import re

from agents import function_tool

from web_framework_expanded.provenance import write_provenance
from web_framework_expanded.run_registry import registry
from web_framework_expanded.tools.scenario_tools import current_run_id


def slugify(text: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return safe or "human"


def make_human_tool(expert_name: str, role: str):
    """Build a `@function_tool` that prompts the browser for `expert_name`.

    The tool's exposed name is `ask_human_<slug>` so the orchestrator can
    address each human expert individually.
    """
    slug = slugify(expert_name)
    tool_name = f"ask_human_{slug}"

    def _ask(question: str) -> str:
        """Ask the human expert a question via the browser and return their answer.

        Args:
            question: The full, self-contained question the human should answer.
        """
        rid = current_run_id.get()
        answer = registry.request_human(rid, expert_name, role, question)
        run = registry.get(rid)
        if run is not None:
            try:
                write_provenance(run)  # the answer is a recorded human decision
            except Exception as e:  # pragma: no cover - defensive
                registry.append_log(rid, f"[PROVENANCE ERROR] {e!r}")
        return answer

    _ask.__doc__ = (
        f"Ask the human expert '{expert_name}' ({role}) a question via the "
        f"browser. Pauses the run until the human submits an answer; returns "
        f"the answer string."
    )

    return function_tool(_ask, name_override=tool_name)
