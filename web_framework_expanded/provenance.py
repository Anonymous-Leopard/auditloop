"""Provenance record emitted with every Auditloop run.

`provenance.json` is the single, complete record of a run: the panel, the
setup, the exact models that answered, every human decision (with reviewer
name, timestamp and reason), the gate statistics, and the outputs of every
stage. The PDF report (`report_pdf.py`) is a rendering of this same JSON.

It is written by the runners and Flask routes at every point where an
output is saved, and there is deliberately no setting that turns it off.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import tempfile
import statistics
import threading
from collections import Counter
from typing import Any

from web_framework_expanded.config import (
    CONSOLIDATION_LAYER,
    FRAMEWORK_MODEL,
    FRAMEWORK_REASONING,
    MAX_ORCHESTRATOR_TURNS,
    MAX_PATH_TURNS,
    MAX_RECOMMENDATIONS_TURNS,
    MIN_REASON_CHARS,
    MODEL_CATALOG,
    PROVENANCE_SCHEMA_VERSION,
)
from web_framework_expanded.run_registry import Run, seconds_between, utc_now
from web_framework_expanded import rag  # RAG hook (optional package)


NOTICE_TEXT = (
    "An Auditloop run is a preliminary first-party review and must not be "
    "represented as an independent audit."
)

PROVENANCE_FILENAME = "provenance.json"

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_PROMPTS_DIR = os.path.join(_PKG_DIR, "prompts")
OUTPUTS_DIR = os.path.join(_PKG_DIR, "outputs")

# Route threads and worker threads may both write; serialize the writes.
_WRITE_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Hash helpers
# ---------------------------------------------------------------------------


def _sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def prompt_templates_fingerprint() -> dict[str, Any]:
    """SHA-256 of every prompt template source file, plus a combined hash.

    The combined hash is the prompt "version tag": it changes whenever any
    template changes.
    """
    files: dict[str, str] = {}
    for path in sorted(glob.glob(os.path.join(_PROMPTS_DIR, "*.py"))):
        name = os.path.basename(path)
        if name == "__init__.py":
            continue
        with open(path, "rb") as f:
            files[name] = hashlib.sha256(f.read()).hexdigest()
    combined = hashlib.sha256(
        "\n".join(f"{k}:{v}" for k, v in files.items()).encode("utf-8")
    ).hexdigest()
    return {"combined_sha256": combined, "files": files}


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


def _expert_pair(run: Run, cfg: dict) -> tuple[str, str | None]:
    """An expert's model and reasoning level; a row without them uses the run default."""
    if "model" in cfg:
        return cfg.get("model"), cfg.get("reasoning_effort")
    return run.domain_model, run.domain_reasoning


def _panel(run: Run) -> list[dict[str, Any]]:
    panel = []
    for cfg in run.agents_config:
        is_human = cfg.get("type") == "human"
        model, effort = _expert_pair(run, cfg)
        entry: dict[str, Any] = {
            "name": cfg.get("name"),
            "kind": "human" if is_human else "llm",
            "tool_description": cfg.get("tool_description"),
        }
        if is_human:
            entry["role"] = cfg.get("role")
            entry["note"] = (
                "Human domain expert. Questions are relayed by an LLM wrapper "
                f"agent ({model}/{effort or 'no reasoning'}); the assessment "
                "itself is the human's answer, recorded in the decision log."
            )
            entry["relay_model"] = model
            entry["relay_reasoning_effort"] = effort
        else:
            entry["responsibilities"] = cfg.get("responsibilities")
            entry["model"] = model
            entry["reasoning_effort"] = effort
        name = cfg.get("name")
        errors = run.expert_errors.get(name) or []
        if name in run.expert_outputs:
            entry["status"] = "contributed"
        elif errors:
            entry["status"] = "failed"
        else:
            entry["status"] = "not consulted" if run.final_output else "pending"
        if errors:
            entry["errors"] = errors
        panel.append(entry)
    return panel


def _setup(run: Run) -> dict[str, Any]:
    docs = [
        {
            "id": d.get("id"),
            "category": d.get("category"),
            "title": d.get("title"),
            "filename": d.get("filename"),
            "chars": d.get("chars"),
            "sha256": _sha256_text(d.get("content") or ""),
            **({"file_sha256": d["file_sha256"]} if d.get("file_sha256") else {}),
            **({"stored_path": d["stored_path"]} if d.get("stored_path") else {}),
        }
        for d in run.context_documents
    ]
    frameworks = [d for d in docs if d["category"] == "policy_or_framework"]
    return {
        "scenario_sha256": _sha256_text(run.scenario),
        "scenario": run.scenario,
        "scenario_files": [
            {k: v for k, v in f.items() if not k.startswith("_")} for f in run.scenario_files
        ],
        "context_documents": docs,
        "frameworks_supplied": frameworks,
        "consolidation_layer": CONSOLIDATION_LAYER,
        "prompt_templates": prompt_templates_fingerprint(),
        "domain_expert_default": {
            "model": run.domain_model,
            "reasoning_effort": run.domain_reasoning,
            "note": "Pre-fills each expert row on the Setup page; each expert's "
                    "own pair is in `panel`.",
        },
        "model_catalog": {
            "note": "Model / reasoning pairs offered on the Setup page for this "
                    "run. An empty list means not a reasoning model (no "
                    "reasoning setting sent).",
            "models": {m: list(v["efforts"]) for m, v in MODEL_CATALOG.items()},
        },
        "framework_agents": {
            "model": FRAMEWORK_MODEL,
            "reasoning_effort": FRAMEWORK_REASONING,
            "agents": ["Orchestrator", "Path Generation Agent", "Recommendations Agent"],
        },
        "turn_caps": {
            "orchestrator": MAX_ORCHESTRATOR_TURNS,
            "path_generation": MAX_PATH_TURNS,
            "recommendations": MAX_RECOMMENDATIONS_TURNS,
        },
        "severity_reason_min_chars": MIN_REASON_CHARS,
    }


def _models(run: Run) -> dict[str, Any]:
    """Configured settings per agent, joined with what the API returned."""
    calls = list(run.model_calls)
    by_agent: dict[str, list[dict]] = {}
    for c in calls:
        by_agent.setdefault(c.get("agent") or "(unknown agent)", []).append(c)

    names = list(run.agent_settings.keys())
    names += [n for n in by_agent if n not in run.agent_settings]

    per_agent = []
    for name in names:
        cfg = run.agent_settings.get(name, {})
        agent_calls = by_agent.get(name, [])

        def uniq(key: str) -> list:
            seen = []
            for c in agent_calls:
                v = c.get(key)
                if v not in seen:
                    seen.append(v)
            return seen

        per_agent.append({
            "agent": name,
            "role": cfg.get("role"),
            "configured_model": cfg.get("configured_model"),
            "configured_reasoning_effort": cfg.get("configured_reasoning_effort"),
            "temperature_passed": cfg.get("temperature_passed", "not set (API default)"),
            "top_p_passed": cfg.get("top_p_passed", "not set (API default)"),
            "returned_model_snapshots": uniq("model_snapshot"),
            "returned_reasoning_effort": uniq("reasoning_effort"),
            "returned_temperature": uniq("temperature"),
            "returned_top_p": uniq("top_p"),
            "calls": len(agent_calls),
            "input_tokens": sum(c.get("input_tokens") or 0 for c in agent_calls),
            "output_tokens": sum(c.get("output_tokens") or 0 for c in agent_calls),
            "reasoning_tokens": sum(c.get("reasoning_tokens") or 0 for c in agent_calls),
        })

    snapshots = sorted({c.get("model_snapshot") for c in calls if c.get("model_snapshot")})
    return {
        "capture_method": (
            "Demo run: no model was called. Each entry stands for one prewritten "
            "agent turn."
        ) if run.mock else (
            "Read from the OpenAI Response object of every model call via the "
            "Agents SDK tracing layer (Response.model, .reasoning.effort, "
            ".temperature, .top_p)."
        ),
        "all_snapshots_used": snapshots,
        "total_calls": len(calls),
        "per_agent": per_agent,
        "calls": calls,
    }


_TIMED_GATES = (
    ("human_domain_expert", "Human domain expert answers (question asked to answer saved)"),
    ("severity", "Severity gate (flags shown to each severity decision; includes reviewer-added flags)"),
    ("paths", "Path gate (path set generated to Refine / Proceed)"),
    ("manuscript", "Manuscript gate (version generated to Accept / Send back)"),
)


def _gate_timing(run: Run) -> dict[str, Any]:
    """Time at each gate, from the decision log's shown_at / decided_at."""
    timing: dict[str, Any] = {
        "note": (
            "Wall-clock time from when a gate was shown (made available) to when "
            "the decision was saved, including any idle time. It is not a measure "
            "of reviewer effort."
        ),
    }
    for gate, label in _TIMED_GATES:
        entries = [d for d in run.decision_log if d.get("gate") in (
            (gate, "flags") if gate == "severity" else (gate,))]
        secs = sorted(d["seconds_to_decide"] for d in entries
                      if d.get("seconds_to_decide") is not None)
        shown = sorted(d["shown_at"] for d in entries if d.get("shown_at"))
        decided = sorted(d["decided_at"] for d in entries if d.get("decided_at"))
        first_shown = shown[0] if shown else None
        last_decided = decided[-1] if decided else None
        timing[gate] = {
            "label": label,
            "decisions": len(entries),
            "first_shown_at": first_shown,
            "last_decided_at": last_decided,
            "elapsed_seconds": seconds_between(first_shown, last_decided),
            "median_seconds_to_decide": int(statistics.median(secs)) if secs else None,
            "max_seconds_to_decide": secs[-1] if secs else None,
        }
    return timing


def _gate_statistics(run: Run) -> dict[str, Any]:
    flags = (run.final_output or {}).get("ethical_flags") or []
    log = run.decision_log

    sev_decisions = [d for d in log if d.get("gate") == "severity"]
    refine = [d for d in log if d.get("gate") == "paths" and d.get("action") == "refine"]
    proceed = [d for d in log if d.get("gate") == "paths" and d.get("action") == "proceed"]
    human_answers = [d for d in log if d.get("gate") == "human_domain_expert"]
    added = [(i + 1, f) for i, f in enumerate(flags) if f.get("source") == "reviewer"]
    manuscript = [d for d in log if d.get("gate") == "manuscript"]
    manuscript_send_backs = [d for d in manuscript if d.get("action") == "send_back"]
    manuscript_accept = next((d for d in manuscript if d.get("action") == "accept"), None)

    path_comments = sum(len(d.get("comments") or {}) for d in refine)
    deleted_in_refine = sum(len(d.get("deleted_ids") or []) for d in refine)
    dropped_at_proceed = sum(len(d.get("dropped_ids") or []) for d in proceed)
    revision_instructions = sum(
        1 for d in refine
        if (d.get("comments") or {}) or (d.get("free_text") or "").strip()
        or (d.get("deleted_ids") or [])
    )
    acceptances = len(proceed[-1].get("kept_ids") or []) if proceed else 0

    return {
        "flags": len(flags),
        "flags_raised_by_agents": len(flags) - len(added),
        "severities_set": sum(1 for f in flags if f.get("severity")),
        "severities_by_level": dict(Counter(f.get("severity") for f in flags if f.get("severity"))),
        "severities_by_reviewer": dict(Counter(f.get("severity_set_by") for f in flags if f.get("severity_set_by"))),
        "severity_reasons_recorded": sum(
            1 for f in flags if len((f.get("severity_reason") or "").strip()) >= MIN_REASON_CHARS
        ),
        "severity_revisions": sum(1 for d in sev_decisions if d.get("action") == "revise"),
        "human_domain_expert_answers": len(human_answers),
        "gate_timing": _gate_timing(run),
        "path_sets_generated": len(run.paths_versions),
        "regenerations": len(refine),
        "revision_instructions": revision_instructions,
        "path_edits": {
            "per_path_comments": path_comments,
            "note": "Comments a reviewer attached to an individual path in a Refine round.",
        },
        "path_deletions": {
            "count": deleted_in_refine + dropped_at_proceed,
            "in_refine_rounds": deleted_in_refine,
            "dropped_at_proceed": dropped_at_proceed,
            "reason_required": False,
            "note": "The path card's delete control removes a path without asking for a reason.",
        },
        "acceptances": acceptances,
        "path_gate_reviewers": sorted({d.get("reviewer") for d in refine + proceed if d.get("reviewer")}),
        "rejections_with_reason": {
            "count": 0,
            "control_available": False,
            "note": "No control to reject a single path with a recorded reason yet (to-do item 8).",
        },
        "returns_for_rescoping": {
            "count": 0,
            "control_available": False,
            "note": "No control to return the audit for re-scoping yet (to-do item 9).",
        },
        "reviewer_added_flags": {
            "count": len(added),
            "control_available": True,
            "flag_indices": [i for i, _ in added],
            "by_reviewer": dict(Counter(f.get("added_by") for _, f in added)),
            "note": "Concerns no agent raised, entered and rated by a reviewer at the severity gate.",
        },
        "manuscript_acceptance": {
            "control_available": True,
            "decision": "accepted" if manuscript_accept else None,
            "accepted_by": manuscript_accept.get("reviewer") if manuscript_accept else None,
            "accepted_at": manuscript_accept.get("decided_at") if manuscript_accept else None,
            "accepted_version": manuscript_accept.get("manuscript_version") if manuscript_accept else None,
            "send_backs": len(manuscript_send_backs),
            "versions_generated": len(run.recommendations_versions),
            "note": "The run is complete only once a reviewer accepts the recommendations manuscript.",
        },
    }


def _files(run: Run) -> dict[str, Any]:
    out_dir = run_output_dir(run)
    enriched = os.path.join(out_dir, "enriched_output.json") if out_dir else None
    return {
        "output_dir": out_dir,
        "output_json": run.output_path,
        "enriched_output_json": enriched if enriched and os.path.exists(enriched) else None,
        "paths_json": run.paths_output_path,
        "recommendations_json": run.recommendations_output_path,
        "provenance_json": run.provenance_path,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


# Shown on demo runs ("mode": "mock" in the record).
MOCK_NOTE = (
    "Demo run: the agents' answers were prewritten examples about a fictional "
    "case, and no model was called. The reviewer's decisions are real, but this "
    "record shows how the tool works; it is not a review."
)


def build_provenance(run: Run, status: str) -> dict[str, Any]:
    panel = _panel(run)
    human_experts = [p["name"] for p in panel if p["kind"] == "human"]
    return {
        "notice": NOTICE_TEXT,
        "mode": "mock" if run.mock else "live",
        **({"mock_note": MOCK_NOTE} if run.mock else {}),
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "status": status,
        "generated_at": utc_now(),
        "run": {
            "run_id": run.id,
            "mode": "mock" if run.mock else "live",
            "created_at": run.created_at,
            "phase_times": dict(run.phase_times),
            "lead_reviewer": run.lead_reviewer,
            "state": {
                "audit": run.state,
                "paths": run.path_phase_state,
                "recommendations": run.recommendations_phase_state,
            },
            "error": run.error,
        },
        "panel": panel,
        "human_domain_expert_participated": bool(human_experts),
        "human_domain_experts": human_experts,
        "setup": _setup(run),
        "models": _models(run),
        "gate_statistics": _gate_statistics(run),
        "decision_log": list(run.decision_log),
        "rag": rag.provenance_section(run),  # RAG hook
        "outputs": {
            "expert_analyses": dict(run.expert_outputs),
            "orchestrator_output_with_severities": run.final_output,
            "path_versions": list(run.paths_versions),
            "final_paths": run.paths_output if run.path_phase_state == "done" else None,
            "recommendations": run.recommendations_output,
            "recommendation_versions": list(run.recommendations_versions),
        },
        "files": _files(run),
    }


def provenance_summary(prov: dict[str, Any]) -> dict[str, Any]:
    """Short block printed at the top of the recommendations manuscript."""
    stats = prov.get("gate_statistics") or {}
    models = prov.get("models") or {}
    panel = prov.get("panel") or []
    return {
        "notice": prov.get("notice"),
        "mode": prov.get("mode", "live"),
        "mock_note": prov.get("mock_note"),
        "status": prov.get("status"),
        "run_id": (prov.get("run") or {}).get("run_id"),
        "created_at": (prov.get("run") or {}).get("created_at"),
        "lead_reviewer": (prov.get("run") or {}).get("lead_reviewer"),
        "panel": [
            {
                "name": p.get("name"),
                "kind": p.get("kind"),
                "model": p.get("model") or p.get("relay_model"),
                "reasoning_effort": p.get("reasoning_effort") or p.get("relay_reasoning_effort"),
                "status": p.get("status"),
            }
            for p in panel
        ],
        "human_domain_expert_participated": prov.get("human_domain_expert_participated"),
        "frameworks_supplied": [
            f.get("title") for f in (prov.get("setup") or {}).get("frameworks_supplied") or []
        ],
        "consolidation_layer": (prov.get("setup") or {}).get("consolidation_layer"),
        "prompt_templates_sha256": ((prov.get("setup") or {}).get("prompt_templates") or {}).get("combined_sha256"),
        "model_snapshots": models.get("all_snapshots_used") or [],
        "document_search": rag.summary_line(prov.get("rag")),  # RAG hook
        "gate_statistics": {
            "flags": stats.get("flags"),
            "reviewer_added_flags": (stats.get("reviewer_added_flags") or {}).get("count"),
            "severities_by_level": stats.get("severities_by_level"),
            "severities_by_reviewer": stats.get("severities_by_reviewer"),
            "severity_reasons_recorded": stats.get("severity_reasons_recorded"),
            "path_edits": (stats.get("path_edits") or {}).get("per_path_comments"),
            "revision_instructions": stats.get("revision_instructions"),
            "regenerations": stats.get("regenerations"),
            "acceptances": stats.get("acceptances"),
            "manuscript": stats.get("manuscript_acceptance"),
            "gate_timing": {
                k: {"decisions": v.get("decisions"), "elapsed_seconds": v.get("elapsed_seconds"),
                    "median_seconds_to_decide": v.get("median_seconds_to_decide")}
                for k, v in (stats.get("gate_timing") or {}).items() if isinstance(v, dict)
            },
            "path_deletions_without_reason": (stats.get("path_deletions") or {}).get("count"),
            "rejections_with_reason": (stats.get("rejections_with_reason") or {}).get("count"),
            "returns_for_rescoping": (stats.get("returns_for_rescoping") or {}).get("count"),
        },
    }


def write_provenance(run: Run, status: str | None = None) -> str | None:
    """Write `<run output dir>/provenance.json` atomically.

    Called at every point where a stage output is saved. Returns the path,
    or None if the run has no output directory yet (Phase 1 unfinished).
    """
    out_dir = run_output_dir(run)
    if not out_dir or not os.path.isdir(out_dir):
        return None
    if status is None:
        status = infer_status(run)
    path = os.path.join(out_dir, PROVENANCE_FILENAME)
    with _WRITE_LOCK:
        run.provenance_path = path
        prov = build_provenance(run, status)
        fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=".provenance.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(prov, f, indent=2, ensure_ascii=False, default=str)
            os.replace(tmp, path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
    return path


def run_output_dir(run: Run) -> str | None:
    if run.output_dir:
        return run.output_dir
    if run.output_path:
        return os.path.dirname(run.output_path)
    return None


def infer_status(run: Run) -> str:
    if run.state == "error" or run.path_phase_state == "error" or run.recommendations_phase_state == "error":
        return "error"
    if run.recommendations_phase_state == "done":
        return "complete"
    return "in_progress"


def load_provenance(run: Run | None, run_id: str) -> dict[str, Any] | None:
    """Fresh provenance for an in-memory run, else the copy saved on disk."""
    if run is not None and run_output_dir(run):
        path = write_provenance(run)
        if path:
            return _read(path)
    for path in glob.glob(os.path.join(OUTPUTS_DIR, f"*_{run_id}", PROVENANCE_FILENAME)):
        return _read(path)
    return None


def _read(path: str) -> dict[str, Any] | None:
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
