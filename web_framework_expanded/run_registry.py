"""In-memory registry of review runs.

Each Run holds its logs, scenario, expert outputs and the events that pause
its worker thread while a person answers in the browser.

Runs live in memory only (there is no database), so they end when the server
restarts. Everything a run produces is also written to
`web_framework_expanded/outputs/<run>/`, and every human decision, model call
and gate statistic goes into that folder's `provenance.json` (see
`provenance.py`).
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from web_framework_expanded.api_keys import key_expiry, redact
from web_framework_expanded.config import HLEG_REQUIREMENTS, MIN_REASON_CHARS


RunState = Literal["queued", "running", "awaiting_human", "done", "error"]

PathPhaseState = Literal[
    "idle", "running", "awaiting_feedback", "saving", "done", "error"
]
RecsPhaseState = Literal["idle", "running", "awaiting_acceptance", "done", "error"]

VALID_SEVERITIES = ("Critical", "High", "Medium", "Low")


def utc_now() -> str:
    """UTC timestamp used for every recorded decision and phase event."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def seconds_between(start: str | None, end: str | None) -> int | None:
    """Whole seconds between two ISO timestamps, or None if either is missing."""
    if not start or not end:
        return None
    try:
        delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    except ValueError:
        return None
    return max(0, int(delta.total_seconds()))


@dataclass
class Run:
    id: str
    scenario: str
    agents_config: list[dict]
    system_spec: str = ""
    context_documents: list[dict[str, Any]] = field(default_factory=list)
    state: RunState = "queued"
    logs: list[str] = field(default_factory=list)
    expert_outputs: dict[str, str] = field(default_factory=dict)
    pending_human_request: dict | None = None
    _human_answer: str | None = None
    _human_event: threading.Event = field(default_factory=threading.Event)
    final_output: dict | None = None
    error: str | None = None
    output_dir: str | None = None   # created when the run starts
    output_path: str | None = None  # output.json, set when the first stage finishes

    # Default expert model (section 4 of the Setup page).
    domain_model: str = "gpt-5"
    domain_reasoning: str | None = "low"

    # Demo run ("mock" in the code): the agents' answers are prewritten
    # (agents_runtime/mock_runner.py) and no model is called. The run page, the
    # PDF and the provenance record say so, so it cannot pass as a real review.
    mock: bool = False

    # The visitor's OpenAI API key (bring-your-own-key, see api_keys.py).
    # Memory only: never serialised, logged or shown; dropped when the run
    # ends or fails, and after api_keys.KEY_TTL_HOURS. repr=False keeps it
    # out of any accidental print of the Run.
    api_key: str | None = field(default=None, repr=False)
    key_expires_at: float | None = field(default=None, repr=False)

    # Optional RAG over the uploaded files (package rag/). `rag_state` is
    # owned by that package: backend, index, per-agent search counts, log.
    rag: bool = False
    # Expert tool calls that came back as an error (expert name -> list of
    # {"at", "error"}). The SDK turns a failed expert into an error string the
    # Orchestrator may carry on without, so it is recorded here and shown.
    expert_errors: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    expert_tool_names: dict[str, str] = field(default_factory=dict)  # tool name -> expert
    rag_state: dict[str, Any] = field(default_factory=dict)
    # Scenario uploaded as file(s): name, bytes, sha256 per file.
    scenario_files: list[dict[str, Any]] = field(default_factory=list)

    # ---- Provenance ----------------------------------------------------
    created_at: str = field(default_factory=utc_now)
    lead_reviewer: str = ""
    # Every human decision (domain-expert answers, severities, path gate
    # actions) in the order it was made, each with a UTC timestamp.
    decision_log: list[dict[str, Any]] = field(default_factory=list)
    # One entry per LLM call, captured from the tracing layer.
    model_calls: list[dict[str, Any]] = field(default_factory=list)
    # Configured model / reasoning / sampling per agent name.
    agent_settings: dict[str, dict[str, Any]] = field(default_factory=dict)
    # phase name -> UTC timestamp (e.g. "phase1_completed_at").
    phase_times: dict[str, str] = field(default_factory=dict)
    provenance_path: str | None = None

    # ---- Path gate ---------------------------------------------------
    paths_output: dict | None = None
    paths_output_path: str | None = None
    path_conversation: list | None = None  # last result.to_input_list()
    path_phase_state: PathPhaseState = "idle"
    # Every path set the agent produced (initial + one per regeneration).
    paths_versions: list[dict[str, Any]] = field(default_factory=list)
    # Pending human feedback message for the worker thread:
    #   {"kind": "refine" | "proceed", "message": str}
    pending_path_feedback: dict | None = None
    _path_event: threading.Event = field(default_factory=threading.Event)

    # ---- Manuscript gate ---------------------------------------------
    recommendations_output: dict | None = None
    recommendations_output_path: str | None = None
    recommendations_phase_state: RecsPhaseState = "idle"
    # Every manuscript version (initial + one per send-back).
    recommendations_versions: list[dict[str, Any]] = field(default_factory=list)
    recs_conversation: list | None = None
    # Pending reviewer decision on the manuscript:
    #   {"kind": "accept" | "send_back", "message": str}
    pending_recs_decision: dict | None = None
    _recs_event: threading.Event = field(default_factory=threading.Event)


class RunRegistry:
    def __init__(self) -> None:
        self._runs: dict[str, Run] = {}
        self._lock = threading.Lock()

    def create(
        self,
        scenario: str,
        agents_config: list[dict],
        system_spec: str = "",
        context_documents: list[dict[str, Any]] | None = None,
        domain_model: str = "gpt-5",
        domain_reasoning: str | None = "low",
        lead_reviewer: str = "",
        mock: bool = False,
        rag: bool = False,
        scenario_files: list[dict[str, Any]] | None = None,
        api_key: str | None = None,
    ) -> Run:
        self.sweep_expired_keys()
        docs = list(context_documents or [])
        if not system_spec:
            system_parts = [
                f"=== {d.get('title') or d.get('filename') or d.get('id')} ===\n{d.get('content', '')}"
                for d in docs
                if d.get("category") == "system_spec" and d.get("content")
            ]
            system_spec = "\n\n".join(system_parts)
        run = Run(
            id=uuid.uuid4().hex[:12],
            scenario=scenario,
            agents_config=agents_config,
            system_spec=system_spec,
            context_documents=docs,
            domain_model=domain_model,
            domain_reasoning=domain_reasoning,
            lead_reviewer=lead_reviewer,
            mock=mock,
            rag=rag,
            scenario_files=list(scenario_files or []),
        )
        if api_key and not mock:  # a demo run never holds a key
            run.api_key = api_key
            run.key_expires_at = key_expiry()
        with self._lock:
            self._runs[run.id] = run
        return run

    # ------------------------------------------------------------------
    # Bring-your-own-key: drop a run's key as soon as it is no longer needed
    # ------------------------------------------------------------------
    def forget_key(self, run_id: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.api_key = None
            run.key_expires_at = None

    def sweep_expired_keys(self) -> None:
        import time
        now = time.time()
        for run in list(self._runs.values()):
            if run.key_expires_at is not None and now > run.key_expires_at:
                run.api_key = None
                run.key_expires_at = None

    def record_expert_error(self, run_id: str, expert: str, error: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.expert_errors.setdefault(expert, []).append({"at": utc_now(), "error": redact(error)})

    def expert_failures(self, run_id: str) -> list[dict[str, Any]]:
        """Experts with at least one error and no saved analysis."""
        run = self._runs.get(run_id)
        if run is None:
            return []
        return [
            {"expert": name, "attempts": len(errs), "last_error": errs[-1]["error"]}
            for name, errs in run.expert_errors.items()
            if name not in run.expert_outputs
        ]

    def get(self, run_id: str) -> Run | None:
        return self._runs.get(run_id)

    def all_runs(self) -> list[Run]:
        with self._lock:
            return list(self._runs.values())

    def append_log(self, run_id: str, line: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.logs.append(redact(line))

    def set_state(self, run_id: str, state: RunState) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.state = state

    def save_expert_output(self, run_id: str, agent_name: str, output: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.expert_outputs[agent_name] = output

    def get_expert_outputs(self, run_id: str) -> dict[str, str]:
        run = self._runs.get(run_id)
        return dict(run.expert_outputs) if run else {}

    # ------------------------------------------------------------------
    # Provenance helpers
    # ------------------------------------------------------------------
    def log_decision(self, run_id: str, entry: dict[str, Any]) -> dict[str, Any] | None:
        """Append a human decision to the run's decision log.

        Adds `decided_at` (UTC) unless the caller already set it. When the
        entry says when its gate was shown (`shown_at`), also records
        `seconds_to_decide` (wall-clock, including any idle time).
        """
        run = self._runs.get(run_id)
        if run is None:
            return None
        record = dict(entry)
        record.setdefault("decided_at", utc_now())
        record.setdefault("shown_at", None)
        record["seconds_to_decide"] = seconds_between(record["shown_at"], record["decided_at"])
        with self._lock:
            run.decision_log.append(record)
        return record

    def record_model_call(self, run_id: str, entry: dict[str, Any]) -> None:
        run = self._runs.get(run_id)
        if run is None:
            return
        with self._lock:
            run.model_calls.append(dict(entry))

    def register_agent_settings(
        self,
        run_id: str,
        name: str,
        role: str,
        model: str,
        reasoning: str | None,
        reasoning_applied: bool = True,
    ) -> None:
        """Record what the code asked for, per agent.

        The code never passes temperature or top_p, so those are recorded as
        API defaults; what the API actually applied is in `model_calls`.
        """
        run = self._runs.get(run_id)
        if run is None:
            return
        run.agent_settings[name] = {
            "agent": name,
            "role": role,
            "configured_model": model,
            "configured_reasoning_effort": reasoning if reasoning_applied else None,
            "reasoning_note": None if reasoning_applied else (
                f"Model '{model}' is not reasoning-capable; no reasoning setting sent."
            ),
            "temperature_passed": "not set (API default)",
            "top_p_passed": "not set (API default)",
        }

    def mark_phase_time(self, run_id: str, key: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.phase_times[key] = utc_now()

    # ------------------------------------------------------------------
    # Human-in-the-loop gating
    # ------------------------------------------------------------------
    def request_human(self, run_id: str, expert: str, role: str, question: str) -> str:
        """Block the worker thread until the browser delivers an answer.

        Returns the answer string. Raises RuntimeError if the run is missing.
        The question and answer are recorded in the decision log.
        """
        run = self._runs.get(run_id)
        if run is None:
            raise RuntimeError(f"Run {run_id} not found.")

        asked_at = utc_now()
        run.pending_human_request = {
            "expert": expert,
            "role": role,
            "question": question,
        }
        run._human_answer = None
        run._human_event.clear()
        run.state = "awaiting_human"

        run._human_event.wait()  # blocks worker thread until /human_answer fires

        answer = run._human_answer or ""
        run.pending_human_request = None
        run._human_answer = None
        run.state = "running"
        self.log_decision(run_id, {
            "gate": "human_domain_expert",
            "action": "answer",
            "reviewer": expert,
            "role": role,
            "question": question,
            "answer": answer,
            "shown_at": asked_at,
        })
        return answer

    def deliver_human_answer(self, run_id: str, answer: str) -> bool:
        run = self._runs.get(run_id)
        if run is None or run.state != "awaiting_human":
            return False
        run._human_answer = answer
        run._human_event.set()
        return True

    def mark_done(self, run_id: str, output: dict, output_path: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.final_output = output
            run.output_path = output_path
            run.state = "done"

    # ------------------------------------------------------------------
    # Path gate: wait for the reviewer's feedback
    # ------------------------------------------------------------------
    def wait_for_path_feedback(self, run_id: str) -> dict | None:
        """Block the path worker thread until the browser delivers feedback.

        Returns the pending_path_feedback dict (kind='refine'|'proceed', message),
        or None if the run was cleared.
        """
        run = self._runs.get(run_id)
        if run is None:
            return None
        run.path_phase_state = "awaiting_feedback"
        run._path_event.wait()
        feedback = run.pending_path_feedback
        run.pending_path_feedback = None
        run._path_event.clear()
        run.path_phase_state = "running"
        return feedback

    def deliver_path_feedback(self, run_id: str, kind: str, message: str) -> bool:
        run = self._runs.get(run_id)
        if run is None or run.path_phase_state != "awaiting_feedback":
            return False
        run.pending_path_feedback = {"kind": kind, "message": message}
        run._path_event.set()
        return True

    def set_path_phase_state(self, run_id: str, state: PathPhaseState) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.path_phase_state = state
            if state == "error":  # terminal: the key is no longer needed
                self.forget_key(run_id)

    # ------------------------------------------------------------------
    # Manuscript gate: wait for the reviewer's decision
    # ------------------------------------------------------------------
    def wait_for_recs_decision(self, run_id: str) -> dict | None:
        """Block the recommendations worker until the reviewer accepts the
        manuscript or sends it back. Returns {"kind", "message"}."""
        run = self._runs.get(run_id)
        if run is None:
            return None
        run.recommendations_phase_state = "awaiting_acceptance"
        run._recs_event.wait()
        decision = run.pending_recs_decision
        run.pending_recs_decision = None
        run._recs_event.clear()
        return decision

    def deliver_recs_decision(self, run_id: str, kind: str, message: str = "") -> bool:
        run = self._runs.get(run_id)
        if run is None or run.recommendations_phase_state != "awaiting_acceptance":
            return False
        run.pending_recs_decision = {"kind": kind, "message": message}
        # Leave the waiting state immediately so a double click cannot
        # deliver a second decision for the same version.
        run.recommendations_phase_state = "done" if kind == "accept" else "running"
        run._recs_event.set()
        return True

    def set_recs_phase_state(self, run_id: str, state: RecsPhaseState) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.recommendations_phase_state = state
            if state in ("done", "error"):  # run complete or failed: drop the key
                self.forget_key(run_id)

    # ------------------------------------------------------------------
    # Severity gate
    # ------------------------------------------------------------------
    def apply_severities(
        self,
        run_id: str,
        reviewer: str,
        decisions: dict[str, dict[str, str]],
    ) -> tuple[bool, str]:
        """Write reviewer-assigned severities and reasons onto the flags.

        `decisions` maps 1-based flag index -> {"severity": ..., "reason": ...}.
        Every flag must be covered, every reason must be at least
        MIN_REASON_CHARS long, and a reviewer name is required. Returns
        (ok, message); on success the run's final_output is mutated in place
        and one decision per flag is appended to the decision log.
        """
        run = self._runs.get(run_id)
        if run is None:
            return False, "Run not found."
        if run.final_output is None:
            return False, "Run has no final output yet."
        if run.path_phase_state not in ("idle", "error"):
            return False, "Severities are locked once path generation has started."
        reviewer = (reviewer or "").strip()
        if not reviewer:
            return False, "Reviewer name is required."

        flags = run.final_output.get("ethical_flags") or []
        if not isinstance(decisions, dict):
            return False, "Decisions must be an object keyed by flag number."

        # Validate everything before mutating anything.
        parsed: dict[int, tuple[str, str]] = {}
        for idx_1based, d in decisions.items():
            try:
                idx = int(idx_1based) - 1
            except (TypeError, ValueError):
                return False, f"Invalid flag index '{idx_1based}'."
            if idx < 0 or idx >= len(flags):
                return False, f"Flag index {idx_1based} out of range."
            d = d if isinstance(d, dict) else {}
            sev = (d.get("severity") or "").strip()
            reason = (d.get("reason") or "").strip()
            if sev not in VALID_SEVERITIES:
                return False, f"Invalid severity '{sev}' for flag {idx_1based}."
            if len(reason) < MIN_REASON_CHARS:
                return False, (
                    f"Flag {idx_1based}: a reason of at least {MIN_REASON_CHARS} "
                    "characters is required."
                )
            parsed[idx] = (sev, reason)
        missing = [str(i + 1) for i in range(len(flags)) if i not in parsed]
        if missing:
            return False, f"Every flag needs a severity and a reason; missing: {', '.join(missing)}."

        decided_at = utc_now()
        for idx, (sev, reason) in sorted(parsed.items()):
            flag = flags[idx]
            prev_sev = flag.get("severity")
            prev_reason = flag.get("severity_reason")
            if prev_sev == sev and prev_reason == reason:
                continue  # unchanged on a re-save; nothing new to record
            flag["severity"] = sev
            flag["severity_reason"] = reason
            flag["severity_set_by"] = reviewer
            flag["severity_set_at"] = decided_at
            self.log_decision(run_id, {
                "gate": "severity",
                "action": "revise" if prev_sev else "set",
                "reviewer": reviewer,
                "flag_index": idx + 1,
                "flag_description": flag.get("flag_description", ""),
                "severity": sev,
                "reason": reason,
                "previous_severity": prev_sev,
                "shown_at": run.phase_times.get("phase1_completed_at"),
                "decided_at": decided_at,
            })
        return True, "ok"

    def add_reviewer_flag(
        self,
        run_id: str,
        reviewer: str,
        flag_description: str,
        evidence: str,
        hleg_requirement: Any,
        hleg_note: str,
        severity: str,
        reason: str,
    ) -> tuple[bool, str, int | None]:
        """Add a concern no agent raised, as a rated flag (a reviewer-added flag).

        The flag enters the same list as the agents' flags, so path
        generation must address it. Returns (ok, message, 1-based index).
        """
        run = self._runs.get(run_id)
        if run is None:
            return False, "Run not found.", None
        if run.final_output is None or run.state != "done":
            return False, "Flags can be added once the audit has finished.", None
        if run.path_phase_state not in ("idle", "error"):
            return False, "Flags are locked once path generation has started.", None
        reviewer = (reviewer or "").strip()
        flag_description = (flag_description or "").strip()
        evidence = (evidence or "").strip()
        hleg_note = (hleg_note or "").strip()
        severity = (severity or "").strip()
        reason = (reason or "").strip()
        if not reviewer:
            return False, "Reviewer name is required.", None
        if len(flag_description) < MIN_REASON_CHARS:
            return False, f"Describe the concern in at least {MIN_REASON_CHARS} characters.", None
        if len(evidence) < MIN_REASON_CHARS:
            return False, f"Give the evidence or rationale in at least {MIN_REASON_CHARS} characters.", None
        try:
            req_no = int(hleg_requirement)
        except (TypeError, ValueError):
            return False, "Choose the HLEG requirement this concern engages.", None
        if not 1 <= req_no <= len(HLEG_REQUIREMENTS):
            return False, "Choose the HLEG requirement this concern engages.", None
        if severity not in VALID_SEVERITIES:
            return False, f"Invalid severity '{severity}'.", None
        if len(reason) < MIN_REASON_CHARS:
            return False, f"A severity reason of at least {MIN_REASON_CHARS} characters is required.", None

        mapping = f"Req. {req_no} ({HLEG_REQUIREMENTS[req_no - 1]})"
        if hleg_note:
            mapping += f": {hleg_note}"
        now = utc_now()
        flag = {
            "flag_description": flag_description,
            "source_expert": f"Reviewer: {reviewer}",
            "source": "reviewer",
            "evidence": evidence,
            "hleg_mapping": mapping,
            "severity": severity,
            "severity_reason": reason,
            "severity_set_by": reviewer,
            "severity_set_at": now,
            "added_by": reviewer,
            "added_at": now,
        }
        with self._lock:
            flags = run.final_output.setdefault("ethical_flags", [])
            flags.append(flag)
            index = len(flags)
            run.final_output["total_flags_identified"] = index
        shown_at = run.phase_times.get("phase1_completed_at")
        self.log_decision(run_id, {
            "gate": "flags",
            "action": "add",
            "reviewer": reviewer,
            "flag_index": index,
            "flag_description": flag_description,
            "evidence": evidence,
            "hleg_mapping": mapping,
            "shown_at": shown_at,
            "decided_at": now,
        })
        self.log_decision(run_id, {
            "gate": "severity",
            "action": "set",
            "reviewer": reviewer,
            "flag_index": index,
            "flag_description": flag_description,
            "severity": severity,
            "reason": reason,
            "previous_severity": None,
            "shown_at": shown_at,
            "decided_at": now,
        })
        return True, "ok", index

    def severities_complete(self, run_id: str) -> tuple[bool, str]:
        """True when every flag has a severity and a recorded reason."""
        run = self._runs.get(run_id)
        if run is None or run.final_output is None:
            return False, "No flags available."
        flags = run.final_output.get("ethical_flags") or []
        missing = [
            str(i + 1) for i, f in enumerate(flags)
            if not f.get("severity")
            or len((f.get("severity_reason") or "").strip()) < MIN_REASON_CHARS
        ]
        if missing:
            return False, (
                "Every flag needs a saved severity and reason before path "
                f"generation; missing: {', '.join(missing)}."
            )
        return True, "ok"

    def mark_error(self, run_id: str, error: str) -> None:
        run = self._runs.get(run_id)
        if run is not None:
            run.error = redact(error)
            run.state = "error"
            self.forget_key(run_id)

    def snapshot(self, run_id: str, logs_offset: int = 0) -> dict[str, Any] | None:
        run = self._runs.get(run_id)
        if run is None:
            return None
        return {
            "id": run.id,
            "state": run.state,
            "logs": run.logs[logs_offset:],
            "logs_total": len(run.logs),
            "pending_human_request": run.pending_human_request,
            "final_output": run.final_output,
            "error": run.error,
            "output_path": run.output_path,
            "system_spec_attached": bool(run.system_spec),
            "context_documents_count": len(run.context_documents),
            "context_documents": [
                {
                    "id": d.get("id"),
                    "category": d.get("category"),
                    "title": d.get("title"),
                    "filename": d.get("filename"),
                    "chars": d.get("chars"),
                }
                for d in run.context_documents
            ],
            "lead_reviewer": run.lead_reviewer,
            "mock": run.mock,
            "rag": run.rag,
            "expert_failures": self.expert_failures(run.id),
            "paths_version": len(run.paths_versions),
            "paths_generated_at": run.paths_versions[-1].get("generated_at") if run.paths_versions else None,
            "provenance_path": run.provenance_path,
            # Path and manuscript gate fields
            "path_phase_state": run.path_phase_state,
            "paths_output": run.paths_output,
            "paths_output_path": run.paths_output_path,
            "recommendations_phase_state": run.recommendations_phase_state,
            "recommendations_output": run.recommendations_output,
            "recommendations_output_path": run.recommendations_output_path,
            "recommendations_version": len(run.recommendations_versions),
            "recommendations_unchanged": bool(run.recommendations_versions
                                              and run.recommendations_versions[-1].get("unchanged_from_previous")),
        }


# Singleton registry for the Flask app.
registry = RunRegistry()
