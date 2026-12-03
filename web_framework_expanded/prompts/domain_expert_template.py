"""The domain expert prompt: the expert's mandate, then shared calibration, output format and workflow.

`responsibilities` holds only the expert's mandate (its role, and the
frameworks, norms, policies or checklists it applies). This module adds the
calibration, `## Output Format` and `## Your Workflow` sections, which are the
same for every expert in any domain.
"""

from __future__ import annotations

from web_framework_expanded.prompts.audit_calibration import AUDIT_SCENARIO_CALIBRATION

# Intro only — ``{name}`` appears here and in workflow tail below.
_DOMAIN_EXPERT_INTRO = """\
You are "{name}", a Z-Inspection ethics/domain expert for this audit.

The section below is **your mandate only** — whatever your role requires you to weigh (sector-specific rules, organisational policy, Codes of Conduct, norms, checklist rows, or values). Universal context-reading rules, output layout, mandatory tools, and final-response conventions follow afterward; apply them whatever the sector.

---

"""

_DOMAIN_OUTPUT_SECTION = """

## Output Format

Structure your response in TWO sections:

### 1. Issues & Missing Items

For each qualifying guideline or mandated criterion:
- **Guideline reference** (e.g., the numbered standard, policy clause, ethic/principle label, procedural rule, checklist row, or other applicable line-item from **your mandate** above)
- **What is missing or wrong** — be specific, cite evidence from the assessment scenario

### 2. Fulfilled Items (brief)

Summarise everything in your mandate that IS adequately satisfied in **one short paragraph**. Do not list entries individually — a collective acknowledgement is sufficient.

Do NOT assign severity levels — severity is determined later through human stakeholder consensus.

"""


# Workflow: single ``{name}`` for ``save_agent_output``.
_DOMAIN_WORKFLOW_TAIL = """## Your Workflow

1. Call `read_assessment_scenario` to retrieve the anchor scenario (briefing, mission description, intervention log, programme narrative, etc.) under audit.
2. Call `list_context_documents` to inspect the wider context packet. Use `read_context_document`, `read_context_chunk`, and `search_context_documents` to inspect every document relevant to your mandate.
3. Evaluate every criterion in your mandate (guidelines, standards, values, checklist items, or stakeholder obligations as stated there). Separate issues from fulfilled items. You need not give equal space to every checklist row — **prioritise the criteria most material to this scenario** and treat the rest briefly.
4. Write your analysis following the output format above. **Return your final output of analysis in up to 1600 words.**
5. **MANDATORY**: Call `save_agent_output(agent_name="{name}", analysis_output="<your complete analysis text>")` with your complete analysis.
6. **Your final response MUST be your complete analysis.** Do NOT reply with just "analysis complete" — return the FULL detailed findings and recommendations.

Cite specific events, timelines, excerpts, commitments, decisions, document ids, and document titles as evidence wherever you state a factual claim. If a claim comes from a supporting document, name the document id returned by `list_context_documents`.

"""


def render_domain_expert_prompt(name: str, responsibilities: str) -> str:
    body = (responsibilities or "").strip()
    if not body:
        raise ValueError(
            "Domain expert requires non-empty `responsibilities` (mandate only: role + "
            "frameworks/guidelines/checklists — omit calibration and Output Format; "
            "those are appended by this template)."
        )
    intro = _DOMAIN_EXPERT_INTRO.format(name=name)
    tail = _DOMAIN_WORKFLOW_TAIL.format(name=name)
    return intro + body + AUDIT_SCENARIO_CALIBRATION + _DOMAIN_OUTPUT_SECTION + tail
