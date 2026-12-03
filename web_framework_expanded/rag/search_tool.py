"""The `search_documents` tool, one instance per agent.

It exists so agents ask for what they need and stop:
  * a per-agent budget of tool calls (config.RAG_BUDGETS);
  * up to RAG_MAX_QUERIES_PER_CALL queries per call, so needs are batched;
  * a run-wide cache: an exact or near repeat (term Jaccard >= 0.8) is served
    from the cache, free; a call that only repeats this agent's own queries
    is refused;
  * short replies (RAG_TOP_K hits, RAG_SNIPPET_CHARS each, RAG_REPLY_CHARS
    in total);
  * every call logged to run.rag_state["searches"] and the run log.
"""

from __future__ import annotations

import re
import threading

from agents import function_tool

from web_framework_expanded.config import (
    RAG_BUDGETS,
    RAG_MAX_QUERIES_PER_CALL,
    RAG_REPLY_CHARS,
    RAG_SNIPPET_CHARS,
    RAG_TOP_K,
)
from web_framework_expanded.run_registry import registry, utc_now

_LOCK = threading.Lock()
NEAR_DUPLICATE = 0.8

_STOPWORDS = set("""
a an and are as at be by did do does for from has have how in into is it its of on
or that the their there these this to was were what when where which who why will
with about any all can could should would than then them they we you your our
""".split())


def normalise(query: str) -> frozenset[str]:
    return frozenset(t for t in re.findall(r"[a-z0-9]+", query.lower())
                     if t not in _STOPWORDS and len(t) > 1)


def _jaccard(a: frozenset, b: frozenset) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _find_cached(state: dict, key: frozenset, doc_filter: tuple) -> dict | None:
    for entry in state["cache"]:
        if entry["doc_filter"] != doc_filter:
            continue
        if entry["key"] == key or _jaccard(entry["key"], key) >= NEAR_DUPLICATE:
            return entry
    return None


def _titles(run) -> dict[str, str]:
    return {d["id"]: (d.get("title") or d.get("filename") or d["id"]) for d in run.context_documents}


def _format_hits(hits: list[dict], titles: dict[str, str]) -> list[str]:
    if not hits:
        return ["  (no passage matched; the documents may not cover this)"]
    out = []
    for h in hits:
        text = " ".join(h["text"].split())
        if len(text) > RAG_SNIPPET_CHARS:
            text = text[:RAG_SNIPPET_CHARS].rsplit(" ", 1)[0] + " …"
        out.append(f"  [{h['doc_id']} | {titles.get(h['doc_id'], h['doc_id'])} | score {h['score']}] {text}")
    return out


def run_search(run, retriever, kind: str, agent_name: str,
               queries: list[str], document_ids: list[str] | None) -> str:
    """The tool body, separated from the decorator so tests can call it."""
    state = run.rag_state
    budget = RAG_BUDGETS.get(kind, 2)
    titles = _titles(run)

    with _LOCK:
        used = state["used"].get(agent_name, 0)
        record = {"at": utc_now(), "agent": agent_name, "kind": kind,
                  "queries": [], "document_ids": document_ids or None}

        clean = [q.strip() for q in (queries or []) if q and q.strip()]
        if not clean:
            return "[ERROR] Give at least one specific query."
        dropped = clean[RAG_MAX_QUERIES_PER_CALL:]
        clean = clean[:RAG_MAX_QUERIES_PER_CALL]

        unknown = [i for i in (document_ids or []) if i not in titles]
        doc_ids = [i for i in (document_ids or []) if i in titles] or None
        doc_filter = tuple(sorted(doc_ids or []))

        if used >= budget:
            record.update(outcome="refused_budget", budget_left=0,
                          queries=[{"query": q, "source": "refused"} for q in clean])
            state["searches"].append(record)
            registry.append_log(run.id, f"  [RAG] {agent_name}: search refused (budget of {budget} used)")
            return ("Search budget used. Work from what you have and say plainly "
                    "what you could not verify.")

        plan = []  # (query, key, cached_entry or None)
        own_repeats = 0
        for q in clean:
            key = normalise(q)
            entry = _find_cached(state, key, doc_filter)
            if entry and agent_name in entry["seen_by"]:
                own_repeats += 1
            plan.append((q, key, entry))

        if own_repeats == len(plan):
            record.update(outcome="refused_repeat", budget_left=budget - used,
                          queries=[{"query": q, "source": "own_repeat",
                                    "same_as": e["query"]} for q, _, e in plan])
            state["searches"].append(record)
            registry.append_log(run.id, f"  [RAG] {agent_name}: repeat refused")
            return ("Already searched — see your earlier results. Do not rephrase the "
                    f"same question; move on. Searches left: {budget - used}.")

    # Run the backend searches outside the lock (they may hit the network).
    results = []
    backend_calls = 0
    for q, key, entry in plan:
        if entry is not None:
            results.append((q, entry, True))
            continue
        hits = [{"doc_id": h.doc_id, "score": h.score, "text": h.text}
                for h in retriever.search(q, RAG_TOP_K, doc_ids)]
        backend_calls += 1
        entry = {"query": q, "key": key, "doc_filter": doc_filter, "hits": hits,
                 "first_by": agent_name, "seen_by": set()}
        with _LOCK:
            state["cache"].append(entry)
        results.append((q, entry, False))

    with _LOCK:
        if backend_calls:
            state["used"][agent_name] = used + 1
        left = budget - state["used"].get(agent_name, 0)
        lines = [f"search_documents: {len(results)} quer{'y' if len(results) == 1 else 'ies'}, "
                 f"searches left: {left}"]
        if dropped:
            lines.append(f"(only the first {RAG_MAX_QUERIES_PER_CALL} queries were run; "
                         f"ignored: {dropped})")
        if unknown:
            lines.append(f"(unknown document ids ignored: {unknown})")
        for q, entry, cached in results:
            head = f'Q: "{q}"'
            if cached:
                head += f" (cached: same as '{entry['query']}', searched by {entry['first_by']})"
            lines.append(head)
            lines.extend(_format_hits(entry["hits"], titles))
            entry["seen_by"].add(agent_name)
            record["queries"].append({
                "query": q,
                "source": "cache" if cached else "backend",
                **({"same_as": entry["query"]} if cached and entry["query"] != q else {}),
                "hits": [{"doc_id": h["doc_id"], "score": h["score"]} for h in entry["hits"]],
            })
        record.update(outcome="ok", backend_calls=backend_calls, budget_left=left)
        state["searches"].append(record)

    reply = "\n".join(lines)
    if len(reply) > RAG_REPLY_CHARS:
        reply = reply[:RAG_REPLY_CHARS].rsplit("\n", 1)[0] + "\n[reply shortened]"
    summary = "; ".join(f'"{q[:60]}" → {len(e["hits"])}{" (cached)" if c else ""}'
                        for q, e, c in results)
    registry.append_log(run.id, f"  [RAG] {agent_name}: {summary} ({left} left)")
    return reply


def make_search_tool(run, retriever, kind: str, agent_name: str):
    budget = RAG_BUDGETS.get(kind, 2)

    @function_tool(name_override="search_documents")
    def search_documents(queries: list[str], document_ids: list[str] | None = None) -> str:
        """Search the uploaded documents for specific facts.

        Plan first: send everything you need in ONE call (up to 3 queries).
        Name the fact, not the topic. Do not repeat or rephrase a query.

        Args:
            queries: 1-3 specific questions, e.g. "appeal deadline for denied repair requests".
            document_ids: optional ctx ids (from list_context_documents) to search within.
        """
        return run_search(run, retriever, kind, agent_name, queries, document_ids)

    search_documents.description = (
        search_documents.description
        + f" You may call this {budget} time(s) in this run."
    )
    return search_documents
