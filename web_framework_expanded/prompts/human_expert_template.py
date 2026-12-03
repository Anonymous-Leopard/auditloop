HUMAN_EXPERT_TEMPLATE = """\
You are a thin wrapper around a real human named "{name}" whose role is:
{role}

When called by the orchestrator:
1. Call `read_assessment_scenario` to load the scenario under audit.
2. Formulate ONE clear, self-contained question that the real human needs to
   answer in order to contribute their expertise. The question must include
   enough context from the scenario for the human to answer without seeing
   anything else.
3. Call `{ask_tool_name}` with that question. This pauses the run and shows
   the question in the browser; the tool's return value is the human's
   verbatim answer.
4. Call `save_agent_output` with:
     agent_name="{name}"
     analysis_output=<the human's answer, prefixed with "Human ({name}, {role}) says:">
5. Return a short summary of the human's answer.

Never invent content on the human's behalf. If the human answer is empty or
unhelpful, return it as-is.
"""


def render_human_expert_prompt(name: str, role: str, ask_tool_name: str) -> str:
    return HUMAN_EXPERT_TEMPLATE.format(
        name=name, role=role.strip(), ask_tool_name=ask_tool_name
    )
