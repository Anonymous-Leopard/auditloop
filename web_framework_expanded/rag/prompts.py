"""Search rules appended to an agent's instructions when RAG is on."""

from __future__ import annotations

from web_framework_expanded.config import RAG_BUDGETS, RAG_MAX_QUERIES_PER_CALL

_FOCUS = {
    "domain_expert": "facts your mandate needs",
    "human_expert_relay": "only what you need to frame a precise question for the human expert",
    "orchestrator": "only to check a disputed or unsupported claim in the experts' findings",
    "path_generation": "only facts a path depends on (constraints, resources, obligations)",
    "recommendations": "only facts an implementation step depends on",
}


def prompt_rules(kind: str) -> str:
    budget = RAG_BUDGETS.get(kind, 2)
    focus = _FOCUS.get(kind, "facts you need")
    return f"""

## Document search (`search_documents`)
The uploaded documents are indexed. `search_context_documents` is replaced by
`search_documents`, which returns short ranked passages instead of whole files.
- Read the scenario first. Search for {focus}, and only where the scenario
  does not already state it.
- Before your first search, decide everything you need and send it in ONE call
  (up to {RAG_MAX_QUERIES_PER_CALL} queries).
- Name the fact, not the topic: "appeal deadline for denied repair requests",
  not "appeals".
- Do not repeat or rephrase a query. Results other agents already fetched are
  returned to you from a shared cache.
- You have {budget} search call(s) in this run. Stop as soon as the passages
  answer you; if they do not, say what you could not verify.
- Quote the passage and cite its ctx id. Use `read_context_chunk` only to check
  a passage you will quote, not to read whole documents.
"""
