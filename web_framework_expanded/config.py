"""Settings for Auditloop.

The framework agents (Orchestrator, Path Generation, Recommendations) always
use `FRAMEWORK_MODEL` with `FRAMEWORK_REASONING`, so every review runs the
same way. Only the domain experts use the model and reasoning level chosen on
the Setup page.
"""

import os

# ---------------------------------------------------------------------------
# Model catalog: the reasoning levels each model accepts.
#
# Used for the Model / Reasoning dropdowns, for checking the form on the
# server, and in the provenance record. Only levels the installed openai
# package can send are listed (none, minimal, low, medium, high, xhigh). The
# pairs follow OpenAI's model documentation; check them again when models or
# packages change. An empty `efforts` list means the model does not reason,
# and no reasoning setting is sent.
# ---------------------------------------------------------------------------
_GPT5 = ["minimal", "low", "medium", "high"]
MODEL_CATALOG: dict[str, dict] = {
    "gpt-5":        {"efforts": _GPT5, "default": "medium"},
    "gpt-5-mini":   {"efforts": _GPT5, "default": "medium"},
    "gpt-5-nano":   {"efforts": _GPT5, "default": "medium"},
    "gpt-5.1":      {"efforts": ["none", "low", "medium", "high"], "default": "medium"},
    "gpt-5.2":      {"efforts": ["none", "low", "medium", "high", "xhigh"], "default": "medium"},
    "o3":           {"efforts": ["low", "medium", "high"], "default": "medium"},
    "gpt-4.1":      {"efforts": [], "default": None},
    "gpt-4.1-mini": {"efforts": [], "default": None},
    "gpt-4o":       {"efforts": [], "default": None},
}

MODEL_CHOICES = list(MODEL_CATALOG)
# Every reasoning level offered by at least one model.
REASONING_CHOICES = [
    e for e in ["none", "minimal", "low", "medium", "high", "xhigh"]
    if any(e in v["efforts"] for v in MODEL_CATALOG.values())
]

# Models that accept a reasoning setting.
REASONING_CAPABLE_MODELS = {m for m, v in MODEL_CATALOG.items() if v["efforts"]}

# Default model for new experts (section 4 of the Setup page).
DEFAULT_MODEL = "gpt-5"
DEFAULT_REASONING = "medium"

# Framework agents: fixed, not chosen on the Setup page.
FRAMEWORK_MODEL = "gpt-5"
FRAMEWORK_REASONING = "high"


def resolve_model_pair(model: str | None, effort: str | None):
    """Validate a (model, reasoning effort) pair against MODEL_CATALOG.

    Returns (model, effort_or_None, error_or_None). Non-reasoning models
    always resolve to effort None (any effort sent is ignored). A reasoning
    model with no effort given gets the catalog default.
    """
    model = (model or "").strip()
    effort = (effort or "").strip() or None
    entry = MODEL_CATALOG.get(model)
    if entry is None:
        return model, None, f"Unknown model '{model}'."
    if not entry["efforts"]:
        return model, None, None
    if effort is None:
        return model, entry["default"], None
    if effort not in entry["efforts"]:
        return model, None, (
            f"Model '{model}' does not accept reasoning '{effort}' "
            f"(allowed: {', '.join(entry['efforts'])})."
        )
    return model, effort, None

MAX_ORCHESTRATOR_TURNS = 50
MAX_PATH_TURNS = 30
MAX_RECOMMENDATIONS_TURNS = 30

# Severity gate: every severity must come with a written reason of at least
# this many characters before path generation can start.
MIN_REASON_CHARS = 15

# Provenance record format version (bump when provenance.json's shape changes).
PROVENANCE_SCHEMA_VERSION = "1.1"

# HLEG requirement labels, as numbered in prompts/orchestrator_template.py.
# Used by the reviewer's "Add a flag" form at the severity gate.
HLEG_REQUIREMENTS = [
    "Human agency and oversight",
    "Technical robustness and safety",
    "Privacy and data governance",
    "Transparency",
    "Diversity, non-discrimination and fairness",
    "Societal and environmental well-being",
    "Accountability",
]

# The consolidation layer the Orchestrator maps flags onto. Fixed in code
# today (see prompts/orchestrator_template.py); recorded in provenance.
CONSOLIDATION_LAYER = "EU HLEG Ethics Guidelines for Trustworthy AI, 7 requirements (fixed in code)"

# ---------------------------------------------------------------------------
# Optional RAG over uploaded files (package `rag/`; see rag/__init__.py).
# AUDITLOOP_RAG_AVAILABLE=0 hides the option and turns every hook into a no-op.
# AUDITLOOP_RAG=1 ticks the Setup checkbox by default.
# ---------------------------------------------------------------------------
RAG_AVAILABLE = os.environ.get("AUDITLOOP_RAG_AVAILABLE", "1").strip().lower() not in {"0", "false", "no", "off"}
RAG_DEFAULT = os.environ.get("AUDITLOOP_RAG", "").strip().lower() in {"1", "true", "yes", "on"}
# Searches (tool calls) each agent may make per run. One call may carry up
# to RAG_MAX_QUERIES_PER_CALL queries.
RAG_BUDGETS = {
    "domain_expert": 5,
    "human_expert_relay": 2,
    "orchestrator": 5,
    "path_generation": 3,
    "recommendations": 3,
}
RAG_MAX_QUERIES_PER_CALL = 3
RAG_TOP_K = 4                 # hits returned per query
RAG_SNIPPET_CHARS = 700       # max chars per hit
RAG_REPLY_CHARS = 4000        # max chars per tool reply
RAG_SCORE_THRESHOLD = 0.3     # OpenAI vector-store ranking threshold (0-1)
RAG_STORE_EXPIRY_DAYS = 2     # safety net if cleanup never runs
