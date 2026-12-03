"""Capture the exact model snapshot and sampling settings of every LLM call.

The Agents SDK's ``ModelResponse`` does not expose which model snapshot the
API actually served, but the tracing layer does: every Responses-API call is
wrapped in a ``response`` span whose ``span_data.response`` is the full
OpenAI ``Response`` object (``.model`` is the dated snapshot, plus the
``reasoning``, ``temperature`` and ``top_p`` the API applied).

``ModelCallRecorder`` is a tracing processor that listens for those spans and
writes one entry per call into the run's provenance via the RunRegistry.
It is registered once, at import of ``install_model_recorder``'s caller, and
cannot be switched off from the UI.

Attribution:
    run id  — the ``current_run_id`` ContextVar (set in each worker thread's
              root frame and inherited by every asyncio task), with the
              trace's ``group_id`` as a fallback.
    agent   — the response span's parent, which is the agent span.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from agents import add_trace_processor, set_trace_processors
from agents.tracing import TracingProcessor

from web_framework_expanded.api_keys import HOSTED
from web_framework_expanded.run_registry import registry
from web_framework_expanded.tools.scenario_tools import current_run_id


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get(obj: Any, attr: str, default: Any = None) -> Any:
    try:
        return getattr(obj, attr, default)
    except Exception:  # pragma: no cover - defensive
        return default


class ModelCallRecorder(TracingProcessor):
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._agent_spans: dict[str, str] = {}   # span_id -> agent name
        self._trace_groups: dict[str, str] = {}  # trace_id -> group_id (run id)

    # -- traces ----------------------------------------------------------
    def on_trace_start(self, trace) -> None:
        try:
            data = trace.export() or {}
            gid = data.get("group_id")
            if gid:
                with self._lock:
                    self._trace_groups[trace.trace_id] = gid
        except Exception:
            pass

    def on_trace_end(self, trace) -> None:
        try:
            with self._lock:
                self._trace_groups.pop(trace.trace_id, None)
        except Exception:
            pass

    # -- spans -----------------------------------------------------------
    def on_span_start(self, span) -> None:
        try:
            data = span.span_data
            if _get(data, "type") == "agent":
                with self._lock:
                    self._agent_spans[span.span_id] = _get(data, "name", "") or ""
        except Exception:
            pass

    def on_span_end(self, span) -> None:
        try:
            data = span.span_data
            kind = _get(data, "type")
            if kind == "agent":
                with self._lock:
                    self._agent_spans.pop(span.span_id, None)
                return
            if kind != "response":
                return
            response = _get(data, "response")
            if response is None:
                return

            run_id = current_run_id.get(None)
            with self._lock:
                if not run_id:
                    run_id = self._trace_groups.get(span.trace_id)
                agent_name = self._agent_spans.get(span.parent_id or "", "")
            if not run_id:
                return

            reasoning = _get(response, "reasoning")
            usage = _get(response, "usage")
            out_details = _get(usage, "output_tokens_details")
            entry = {
                "called_at": _utc_now(),
                "agent": agent_name or "(unknown agent)",
                "response_id": _get(response, "id"),
                "model_snapshot": _get(response, "model"),
                "reasoning_effort": _get(reasoning, "effort"),
                "temperature": _get(response, "temperature"),
                "top_p": _get(response, "top_p"),
                "service_tier": _get(response, "service_tier"),
                "input_tokens": _get(usage, "input_tokens"),
                "output_tokens": _get(usage, "output_tokens"),
                "reasoning_tokens": _get(out_details, "reasoning_tokens"),
                "error": None,
            }
            registry.record_model_call(run_id, entry)
        except Exception:
            # Provenance capture must never break an audit run.
            pass

    def shutdown(self) -> None:
        pass

    def force_flush(self) -> None:
        pass


_installed = False
_install_lock = threading.Lock()


def install_model_recorder() -> None:
    """Register the recorder with the Agents SDK (idempotent).

    Hosted (AUDITLOOP_HOSTED=1): the recorder is the ONLY trace processor, so
    no trace is exported to an OpenAI dashboard; visitors' runs stay on the
    server. Locally, the SDK's default exporter is kept alongside it.
    """
    global _installed
    with _install_lock:
        if _installed:
            return
        if HOSTED:
            set_trace_processors([ModelCallRecorder()])
        else:
            add_trace_processor(ModelCallRecorder())
        _installed = True
