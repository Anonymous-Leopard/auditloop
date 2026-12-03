"""Optional RAG over the files uploaded for a run.

This package is self-contained. The rest of the app calls ONLY the functions
below, each from a line marked `# RAG hook` (`grep -rn "RAG hook"`). Every
function is a no-op when the run has RAG off, so:

  * switch it off for everyone:  AUDITLOOP_RAG_AVAILABLE=0
  * switch it off for one run:   untick the Setup checkbox
  * remove it:                   delete this folder and the `# RAG hook` lines

Backends (rag/backends.py): the OpenAI vector store for live runs; a local
BM25 index for demo runs, runs without an API key, and as the fallback if
indexing fails. Agents get one capped, cached, logged `search_documents`
tool (rag/search_tool.py) in place of the lexical `search_context_documents`.
"""

from __future__ import annotations

from typing import Any

from web_framework_expanded.api_keys import redact, run_key
from web_framework_expanded.config import RAG_AVAILABLE, RAG_BUDGETS, RAG_DEFAULT
from web_framework_expanded.rag.backends import LocalLexicalBackend, OpenAIVectorStoreBackend
from web_framework_expanded.rag.prompts import prompt_rules as _prompt_rules
from web_framework_expanded.rag.search_tool import make_search_tool
from web_framework_expanded.run_registry import registry, utc_now

__all__ = [
    "available", "default_on", "prepare_run", "active_run", "search_tool_for",
    "prompt_rules", "cleanup_run", "provenance_section", "summary_line",
]

_RETRIEVERS: dict[str, Any] = {}  # run id -> backend instance (not serialisable)

NOTE = ("Agents searched the uploaded files through `search_documents` (capped, "
        "cached, logged) instead of the lexical search. Each search below lists "
        "the agent, its queries, whether the result came from the backend or "
        "the shared cache, and the ids and scores of the passages returned.")


def available() -> bool:
    return RAG_AVAILABLE


def default_on() -> bool:
    return RAG_AVAILABLE and RAG_DEFAULT


def _new_state(run) -> dict:
    return {"enabled": True, "active": False, "backend": None, "fallback_reason": None,
            "index": None, "indexed_at": None, "used": {}, "searches": [], "cache": [],
            "cleanup": None}


def prepare_run(run) -> None:
    """Index the run's documents. Never raises: on failure, falls back to local."""
    if not (RAG_AVAILABLE and getattr(run, "rag", False)):
        return
    run.rag_state = _new_state(run)
    docs = [d for d in run.context_documents if (d.get("content") or "").strip()]
    if not docs:
        registry.append_log(run.id, "[RAG] No files to index; agents keep the standard tools.")
        return

    key = None if run.mock else run_key(run)  # the run's own key, else the server's
    use_local = not key
    retriever = None
    if not use_local:
        try:
            registry.append_log(run.id, f"[RAG] Indexing {len(docs)} file(s) in an OpenAI vector store…")
            retriever = OpenAIVectorStoreBackend(run.id, api_key=key)
            info = retriever.index(docs)
        except Exception as e:
            run.rag_state["fallback_reason"] = redact(f"OpenAI indexing failed: {e}")
            registry.append_log(run.id, f"[RAG] OpenAI indexing failed ({e}); using the local index.")
            try:
                retriever.close() if retriever else None
            except Exception:
                pass
            retriever = None
    else:
        run.rag_state["fallback_reason"] = ("demo run" if run.mock else "no OpenAI API key")

    if retriever is None:
        retriever = LocalLexicalBackend()
        info = retriever.index(docs)

    _RETRIEVERS[run.id] = retriever
    run.rag_state.update(active=True, backend=retriever.name, index=info, indexed_at=utc_now())
    where = info.get("vector_store_id") or f"{info.get('chunks')} local chunks"
    registry.append_log(run.id, f"[RAG] Indexed {len(docs)} file(s) ({retriever.name}: {where}).")


def active_run(run) -> bool:
    return bool(run is not None and getattr(run, "rag", False)
                and (run.rag_state or {}).get("active") and run.id in _RETRIEVERS)


def search_tool_for(run, kind: str, agent_name: str):
    """The per-agent `search_documents` tool, or None when RAG is off."""
    if not active_run(run):
        return None
    return make_search_tool(run, _RETRIEVERS[run.id], kind, agent_name)


def prompt_rules(run, kind: str) -> str:
    return _prompt_rules(kind) if active_run(run) else ""


def cleanup_run(run) -> None:
    """Delete the vector store and uploaded files. Safe to call twice."""
    if run is None:
        return
    retriever = _RETRIEVERS.pop(run.id, None)
    if retriever is None:
        return
    try:
        report = retriever.close()
    except Exception as e:  # pragma: no cover - network
        report = {"errors": [str(e)]}
    if report.get("errors"):
        report["errors"] = [redact(x) for x in report["errors"]]
    run.rag_state["active"] = False
    run.rag_state["cleanup"] = {"at": utc_now(), **report}
    registry.append_log(run.id, f"[RAG] Index removed ({retriever.name}).")


def provenance_section(run) -> dict | None:
    if not getattr(run, "rag", False):
        return None
    st = run.rag_state or {}
    searches = st.get("searches") or []
    queries = [q for s in searches for q in s.get("queries") or []]
    return {
        "enabled": True,
        "note": NOTE,
        "backend": st.get("backend"),
        "fallback_reason": st.get("fallback_reason"),
        "indexed_at": st.get("indexed_at"),
        "index": st.get("index"),
        "budgets_per_agent": dict(RAG_BUDGETS),
        "search_calls_by_agent": dict(st.get("used") or {}),
        "totals": {
            "tool_calls": len(searches),
            "queries": len(queries),
            "backend_searches": sum(1 for q in queries if q.get("source") == "backend"),
            "served_from_cache": sum(1 for q in queries if q.get("source") == "cache"),
            "refused_budget": sum(1 for s in searches if s.get("outcome") == "refused_budget"),
            "refused_repeat": sum(1 for s in searches if s.get("outcome") == "refused_repeat"),
        },
        "searches": searches,
        "cleanup": st.get("cleanup"),
    }


def summary_line(section: dict | None) -> str | None:
    """One line for the run page and the PDF."""
    if not section:
        return None
    t = section.get("totals") or {}
    backend = {"openai_vector_store": "OpenAI vector store",
               "local_lexical": "local index"}.get(section.get("backend"), "not indexed")
    return (f"on ({backend}) · {t.get('tool_calls', 0)} search call(s), "
            f"{t.get('backend_searches', 0)} backend, {t.get('served_from_cache', 0)} cached, "
            f"{t.get('refused_budget', 0) + t.get('refused_repeat', 0)} refused")
