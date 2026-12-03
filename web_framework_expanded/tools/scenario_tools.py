"""Per-run scenario, system-spec, and expert-output tools.

The tools fall into three buckets, one per phase that needs LLM I/O:
    Phase 1-2:  read_assessment_scenario, read_system_being_analyzed,
              save_agent_output, get_all_agent_outputs
    Phase 3:  read_enriched_output, save_paths_output, read_paths_output
    Phase 4:  save_recommendations_output

Per-run state is scoped via `current_run_id` (a ContextVar) and the singleton
RunRegistry, so concurrent audits running in separate Flask worker threads
don't clobber each other.
"""

from __future__ import annotations

import json
import os
import re
from contextvars import ContextVar

from agents import function_tool

from web_framework_expanded.run_registry import registry


current_run_id: ContextVar[str] = ContextVar("current_run_id")


def _run_id() -> str:
    try:
        return current_run_id.get()
    except LookupError as e:
        raise RuntimeError(
            "current_run_id ContextVar not set. The runner must set this before "
            "invoking any agent."
        ) from e


_CONTEXT_CATEGORIES = {
    "system_spec": "System specs",
    "source_evidence": "Source/evidence files",
    "policy_or_framework": "Policies/frameworks/checklists",
    "stakeholder_context": "Stakeholder/context notes",
    "technical_artifact": "Technical artifacts",
    "prior_result_or_baseline": "Prior results/baselines",
    "other": "Other supporting material",
}


def _context_docs() -> list[dict]:
    run = registry.get(_run_id())
    if run is None:
        return []
    return list(run.context_documents or [])


def _find_doc(document_id: str) -> dict | None:
    wanted = (document_id or "").strip()
    for doc in _context_docs():
        if doc.get("id") == wanted:
            return doc
    return None


def _doc_header(doc: dict) -> str:
    category = doc.get("category") or "other"
    label = _CONTEXT_CATEGORIES.get(category, category)
    title = doc.get("title") or doc.get("filename") or doc.get("id")
    filename = doc.get("filename") or "pasted context"
    return f"=== {doc.get('id')} | {label} | {title} | {filename} ==="


@function_tool
def read_assessment_scenario() -> str:
    """Read the scenario currently being audited.
    Call this tool FIRST before performing your analysis."""
    run = registry.get(_run_id())
    if run is None:
        return "[ERROR] No run found for current context."
    if not run.scenario:
        return "[ERROR] Scenario is empty."
    return run.scenario


@function_tool
def list_context_documents() -> str:
    """List every supporting context document available for this run.

    Use this after reading the scenario to decide which documents to inspect.
    """
    docs = _context_docs()
    if not docs:
        return "No supporting context documents were uploaded or pasted for this run."
    rows = []
    for doc in docs:
        category = doc.get("category") or "other"
        label = _CONTEXT_CATEGORIES.get(category, category)
        title = doc.get("title") or doc.get("filename") or doc.get("id")
        filename = doc.get("filename") or "pasted context"
        rows.append(
            f"- {doc.get('id')} | {label} | {title} | {filename} | {doc.get('chars', 0)} chars"
        )
    return "\n".join(rows)


@function_tool
def read_context_document(document_id: str, max_chars: int = 12000) -> str:
    """Read a supporting context document by id.

    Args:
        document_id: The id shown by list_context_documents, e.g. ctx_001.
        max_chars: Maximum characters to return from the beginning of the document.
    """
    doc = _find_doc(document_id)
    if doc is None:
        return f"[ERROR] Context document '{document_id}' not found."
    content = doc.get("content") or ""
    try:
        limit = max(1000, min(int(max_chars), 50000))
    except (TypeError, ValueError):
        limit = 12000
    truncated = content[:limit]
    suffix = ""
    if len(content) > limit:
        suffix = (
            f"\n\n[TRUNCATED: returned {limit} of {len(content)} chars. "
            "Use read_context_chunk for later sections.]"
        )
    return f"{_doc_header(doc)}\n{truncated}{suffix}"


@function_tool
def read_context_chunk(
    document_id: str,
    chunk_index: int,
    chars_per_chunk: int = 8000,
) -> str:
    """Read a fixed-size chunk from a supporting context document.

    Args:
        document_id: The id shown by list_context_documents.
        chunk_index: Zero-based chunk index.
        chars_per_chunk: Chunk size in characters.
    """
    doc = _find_doc(document_id)
    if doc is None:
        return f"[ERROR] Context document '{document_id}' not found."
    content = doc.get("content") or ""
    try:
        size = max(1000, min(int(chars_per_chunk), 30000))
        idx = max(0, int(chunk_index))
    except (TypeError, ValueError):
        size = 8000
        idx = 0
    start = idx * size
    end = start + size
    if start >= len(content):
        return f"[ERROR] Chunk {idx} is out of range for '{document_id}' ({len(content)} chars)."
    total_chunks = max(1, (len(content) + size - 1) // size)
    return (
        f"{_doc_header(doc)}\n[chunk {idx + 1} of {total_chunks}, chars {start}-{min(end, len(content))}]\n"
        f"{content[start:end]}"
    )


@function_tool
def search_context_documents(query: str, max_results: int = 5) -> str:
    """Search supporting context documents with simple lexical matching.

    Returns document ids and short snippets. Use read_context_document or
    read_context_chunk for full evidence before making a finding.
    """
    q = (query or "").strip().lower()
    if not q:
        return "[ERROR] Empty search query."
    terms = [t for t in re.split(r"\W+", q) if len(t) >= 3]
    if not terms:
        return "[ERROR] Search query has no usable terms of length >= 3."
    try:
        limit = max(1, min(int(max_results), 20))
    except (TypeError, ValueError):
        limit = 5
    hits = []
    for doc in _context_docs():
        content = doc.get("content") or ""
        haystack = content.lower()
        score = sum(haystack.count(term) for term in terms)
        if score <= 0:
            continue
        positions = [haystack.find(term) for term in terms if haystack.find(term) >= 0]
        pos = min(positions) if positions else 0
        start = max(0, pos - 220)
        end = min(len(content), pos + 420)
        snippet = content[start:end].replace("\n", " ")
        hits.append((score, doc, snippet))
    if not hits:
        return f"No context documents matched query: {query}"
    hits.sort(key=lambda item: item[0], reverse=True)
    rows = []
    for score, doc, snippet in hits[:limit]:
        rows.append(f"{_doc_header(doc)}\nscore={score}\n...{snippet}...")
    return "\n\n".join(rows)


@function_tool
def read_system_being_analyzed() -> str:
    """Read system-spec context documents for backward compatibility.

    Prefer list_context_documents and read_context_document in expanded runs.
    Returns only documents categorized as system_spec.
    """
    docs = [d for d in _context_docs() if d.get("category") == "system_spec"]
    if docs:
        return "\n\n".join(f"{_doc_header(d)}\n{d.get('content', '')}" for d in docs)
    run = registry.get(_run_id())
    if run is None:
        return "[ERROR] No run found for current context."
    if not run.system_spec:
        return "[ERROR] No system spec uploaded for this run."
    return run.system_spec


@function_tool
def save_agent_output(agent_name: str, analysis_output: str) -> str:
    """Save your complete analysis to the shared workspace for this run.

    Args:
        agent_name: Your exact expert role name as configured by the user.
        analysis_output: Your full structured analysis.
    """
    rid = _run_id()
    registry.save_expert_output(rid, agent_name, analysis_output)
    return f"Output saved for '{agent_name}' ({len(analysis_output)} chars)."


@function_tool
def get_all_agent_outputs() -> str:
    """Retrieve every expert analysis saved so far, separated by headers.
    Use this before synthesising the final list of ethical flags."""
    outputs = registry.get_expert_outputs(_run_id())
    if not outputs:
        return "No agent outputs saved yet."
    parts = []
    for name, body in outputs.items():
        parts.append(f"\n{'=' * 50}\n{name}\n{'=' * 50}\n{body}")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Path gate tools
# ---------------------------------------------------------------------------


@function_tool
def read_enriched_output() -> str:
    """Read the severity-enriched orchestrator output for this run.

    Returns a JSON string containing the scenario summary and every ethical
    flag with its assigned severity. Call this FIRST when generating paths.
    """
    run = registry.get(_run_id())
    if run is None:
        return "[ERROR] No run found for current context."
    if run.final_output is None:
        return "[ERROR] No orchestrator output available yet."
    return json.dumps(run.final_output, indent=2)


@function_tool
def save_paths_output(paths_json: str) -> str:
    """Save the finalised remediation paths to disk as JSON.

    Args:
        paths_json: The complete PathGenerationResult as a JSON string.
    """
    rid = _run_id()
    run = registry.get(rid)
    if run is None:
        return "[ERROR] No run found for current context."
    try:
        parsed = json.loads(paths_json)
    except json.JSONDecodeError as e:
        return f"[ERROR] Invalid JSON: {e}"

    return persist_paths(run, parsed)


def _persist(run, parsed, attr: str, filename: str, label: str) -> str:
    setattr(run, attr, parsed)
    if run.output_path:
        out_dir = os.path.dirname(run.output_path)
        if os.path.isdir(out_dir):
            path = os.path.join(out_dir, filename)
            with open(path, "w") as f:
                json.dump(parsed, f, indent=2)
            setattr(run, attr + "_path", path)
            return f"{label} saved to {path}."
    return f"{label} saved (in-memory only; no output dir available)."


def persist_paths(run, parsed: dict) -> str:
    """Store the PathGenerationResult on the run and write paths.json.

    Shared by the `save_paths_output` tool and the demo runner.
    """
    return _persist(run, parsed, "paths_output", "paths.json", "Paths")


def persist_recommendations(run, parsed: dict) -> str:
    """Store the RecommendationResult on the run and write recommendations.json.

    Shared by the `save_recommendations_output` tool and the demo runner.
    """
    return _persist(run, parsed, "recommendations_output", "recommendations.json", "Recommendations")


@function_tool
def read_paths_output() -> str:
    """Read the finalised remediation paths produced in Phase 3.

    Returns the PathGenerationResult JSON used by the recommendations agent
    as its primary input.
    """
    rid = _run_id()
    run = registry.get(rid)
    if run is None:
        return "[ERROR] No run found for current context."
    if run.paths_output is not None:
        return json.dumps(run.paths_output, indent=2)
    if run.paths_output_path and os.path.exists(run.paths_output_path):
        with open(run.paths_output_path, "r") as f:
            return f.read()
    return "[ERROR] No paths output available. Phase 3 must finish first."


# ---------------------------------------------------------------------------
# Manuscript gate tools
# ---------------------------------------------------------------------------


@function_tool
def save_recommendations_output(recommendations_json: str) -> str:
    """Save the final recommendations to disk as JSON.

    Args:
        recommendations_json: The complete RecommendationResult as a JSON string.
    """
    rid = _run_id()
    run = registry.get(rid)
    if run is None:
        return "[ERROR] No run found for current context."
    try:
        parsed = json.loads(recommendations_json)
    except json.JSONDecodeError as e:
        return f"[ERROR] Invalid JSON: {e}"

    return persist_recommendations(run, parsed)
