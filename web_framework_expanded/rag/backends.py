"""Retrieval backends behind one small interface.

    index(docs)                    -> dict (what was indexed; goes to provenance)
    search(query, k, doc_ids)      -> list[Hit]
    close()                        -> dict (cleanup report)

OpenAIVectorStoreBackend: OpenAI parses, chunks, embeds and ranks the files
                          (vector store + Files API). Costs a little.
LocalLexicalBackend:      BM25 over local chunks. No API call. Used in mock
                          mode, without an API key, and as the fallback.
"""

from __future__ import annotations

import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from web_framework_expanded.config import (
    RAG_SCORE_THRESHOLD,
    RAG_STORE_EXPIRY_DAYS,
)

# File types the OpenAI file_search parser accepts; anything else (e.g. .csv,
# pasted blocks) is uploaded as its extracted text.
_OPENAI_NATIVE = {".pdf", ".docx", ".md", ".txt", ".json", ".py"}


@dataclass
class Hit:
    doc_id: str
    score: float
    text: str


class Retriever(Protocol):
    name: str

    def index(self, docs: list[dict]) -> dict: ...

    def search(self, query: str, k: int, doc_ids: list[str] | None = None) -> list[Hit]: ...

    def close(self) -> dict: ...


# ---------------------------------------------------------------------------
# Local BM25 (no API)
# ---------------------------------------------------------------------------

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if len(t) > 1]


def chunk_text(text: str, size: int = 1200, overlap: int = 200) -> list[str]:
    text = text or ""
    if len(text) <= size:
        return [text] if text.strip() else []
    chunks, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        # Prefer to end on a paragraph or sentence boundary.
        if end < len(text):
            cut = max(text.rfind("\n\n", start, end), text.rfind(". ", start, end))
            if cut > start + size // 2:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


class LocalLexicalBackend:
    name = "local_lexical"

    def __init__(self) -> None:
        self._chunks: list[tuple[str, str, Counter, int]] = []  # doc_id, text, tf, len
        self._df: Counter = Counter()
        self._avg_len = 1.0

    def index(self, docs: list[dict]) -> dict:
        files = []
        for d in docs:
            pieces = chunk_text(d.get("content") or "")
            for piece in pieces:
                toks = _tokens(piece)
                tf = Counter(toks)
                self._chunks.append((d["id"], piece, tf, len(toks)))
                self._df.update(tf.keys())
            files.append({"doc_id": d["id"], "title": d.get("title"), "chunks": len(pieces)})
        if self._chunks:
            self._avg_len = sum(c[3] for c in self._chunks) / len(self._chunks)
        return {"files": files, "chunks": len(self._chunks)}

    def search(self, query: str, k: int, doc_ids: list[str] | None = None) -> list[Hit]:
        terms = set(_tokens(query))
        if not terms or not self._chunks:
            return []
        n = len(self._chunks)
        k1, b = 1.5, 0.75
        scored = []
        for doc_id, text, tf, length in self._chunks:
            if doc_ids and doc_id not in doc_ids:
                continue
            s = 0.0
            for t in terms:
                f = tf.get(t, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5))
                s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * length / self._avg_len))
            if s > 0:
                scored.append(Hit(doc_id, s, text))
        scored.sort(key=lambda h: h.score, reverse=True)
        top = scored[:k]
        if top:  # normalise to 0-1 so scores read like the OpenAI ones
            best = top[0].score
            for h in top:
                h.score = round(h.score / best, 3)
        return top

    def close(self) -> dict:
        self._chunks.clear()
        return {"deleted": "local index dropped"}


# ---------------------------------------------------------------------------
# OpenAI vector store
# ---------------------------------------------------------------------------


class OpenAIVectorStoreBackend:
    name = "openai_vector_store"

    def __init__(self, label: str, api_key: str | None = None) -> None:
        from openai import OpenAI  # imported here so the local path needs no key

        # The run's own key (bring-your-own-key); the client keeps it until
        # cleanup deletes the store, even after the run has dropped its key.
        self._client = OpenAI(api_key=api_key) if api_key else OpenAI()
        self._label = label
        self.vector_store_id: str | None = None
        self._file_ids: list[str] = []
        self._by_file: dict[str, str] = {}  # openai file id -> doc id

    def _upload_payload(self, d: dict) -> tuple[str, bytes]:
        path = d.get("stored_path")
        ext = os.path.splitext(d.get("filename") or "")[1].lower()
        if path and ext in _OPENAI_NATIVE and os.path.isfile(path):
            with open(path, "rb") as f:
                return f"{d['id']}{ext}", f.read()
        return f"{d['id']}.txt", (d.get("content") or "").encode("utf-8")

    def index(self, docs: list[dict]) -> dict:
        store = self._client.vector_stores.create(
            name=f"auditloop-{self._label}",
            expires_after={"anchor": "last_active_at", "days": RAG_STORE_EXPIRY_DAYS},
        )
        self.vector_store_id = store.id
        files = []
        for d in docs:
            name, data = self._upload_payload(d)
            # Files never expire by default; give them the same safety net as
            # the store in case cleanup is interrupted (e.g. server stopped).
            uploaded = self._client.files.create(
                file=(name, data), purpose="assistants",
                expires_after={"anchor": "created_at",
                               "seconds": RAG_STORE_EXPIRY_DAYS * 86400},
            )
            self._file_ids.append(uploaded.id)
            self._by_file[uploaded.id] = d["id"]
            vs_file = self._client.vector_stores.files.create_and_poll(
                uploaded.id,
                vector_store_id=store.id,
                attributes={"doc_id": d["id"]},
            )
            files.append({
                "doc_id": d["id"],
                "title": d.get("title"),
                "uploaded_as": name,
                "openai_file_id": uploaded.id,
                "status": vs_file.status,
                "error": getattr(vs_file.last_error, "message", None) if vs_file.last_error else None,
            })
        failed = [f for f in files if f["status"] != "completed"]
        if files and len(failed) == len(files):
            raise RuntimeError("No file could be indexed: " + "; ".join(
                f"{f['doc_id']}: {f['error'] or f['status']}" for f in failed))
        return {"vector_store_id": store.id, "files": files,
                "expires_after_days_inactive": RAG_STORE_EXPIRY_DAYS}

    def search(self, query: str, k: int, doc_ids: list[str] | None = None) -> list[Hit]:
        kwargs = {}
        if doc_ids:
            eqs = [{"type": "eq", "key": "doc_id", "value": i} for i in doc_ids]
            kwargs["filters"] = eqs[0] if len(eqs) == 1 else {"type": "or", "filters": eqs}
        page = self._client.vector_stores.search(
            self.vector_store_id,
            query=query,
            max_num_results=k,
            ranking_options={"score_threshold": RAG_SCORE_THRESHOLD},
            rewrite_query=False,
            **kwargs,
        )
        hits = []
        for r in page.data:
            doc_id = (r.attributes or {}).get("doc_id") or self._by_file.get(r.file_id, r.filename)
            text = "\n".join(c.text for c in r.content if getattr(c, "text", None))
            hits.append(Hit(str(doc_id), round(float(r.score), 3), text))
        return hits

    def close(self) -> dict:
        report = {"vector_store_deleted": False, "files_deleted": 0, "errors": []}
        if self.vector_store_id:
            try:
                self._client.vector_stores.delete(self.vector_store_id)
                report["vector_store_deleted"] = True
            except Exception as e:  # pragma: no cover - network
                report["errors"].append(f"vector store: {e}")
        for fid in self._file_ids:
            try:
                self._client.files.delete(fid)
                report["files_deleted"] += 1
            except Exception as e:  # pragma: no cover - network
                report["errors"].append(f"{fid}: {e}")
        return report
