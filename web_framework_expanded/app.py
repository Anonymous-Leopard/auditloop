"""Auditloop web app: the Setup page, the run page and every gate's routes.

Run:
    python -m web_framework_expanded.app
"""

from __future__ import annotations

import hashlib
import json
import os
import threading

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, redirect, render_template, request, url_for

_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
for _env_path in (
    os.path.join(_PKG_DIR, ".env"),
    os.path.join(os.path.dirname(_PKG_DIR), ".env"),
):
    if os.path.isfile(_env_path):
        load_dotenv(_env_path)
        break
else:
    load_dotenv()

from web_framework_expanded.agents_runtime.phase34_runner import (
    format_proceed_message,
    format_refine_message,
    format_send_back_message,
    run_paths_phase,
)
from web_framework_expanded.agents_runtime.runner import run_audit
from web_framework_expanded import api_keys, keep_awake
from web_framework_expanded.agents_runtime import mock_fixtures
from web_framework_expanded.config import (
    DEFAULT_MODEL,
    DEFAULT_REASONING,
    FRAMEWORK_MODEL,
    HLEG_REQUIREMENTS,
    MIN_REASON_CHARS,
    MODEL_CATALOG,
    MODEL_CHOICES,
    REASONING_CHOICES,
    resolve_model_pair,
)
from web_framework_expanded.provenance import (
    NOTICE_TEXT,
    load_provenance,
    provenance_summary,
    write_provenance,
)
from web_framework_expanded.report_pdf import render_provenance_pdf
from web_framework_expanded.run_registry import registry
from web_framework_expanded.text_extract import ExtractError, extract_text
from web_framework_expanded import rag  # RAG hook (optional package)


app = Flask(__name__)

# Public hosting (AUDITLOOP_HOSTED=1, set in the Dockerfile): cap the upload
# size so one visitor cannot fill the disk.
if api_keys.HOSTED:
    app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024


@app.errorhandler(413)
def _too_large(_e):
    return "The uploaded files are too large (the limit is 25 MB in total).", 413


@app.route("/healthz", methods=["GET"])
def healthz():
    """A cheap check that the server is up (also used by keep_awake)."""
    return "ok", 200


# On a public server, stay awake while any run is unfinished (see keep_awake.py).
if api_keys.HOSTED:
    keep_awake.start()

# AUDITLOOP_MOCK=1 ticks "Demo mode" on the Setup page by default.
MOCK_DEFAULT = os.environ.get("AUDITLOOP_MOCK", "").strip().lower() in {"1", "true", "yes", "on"}


@app.route("/", methods=["GET"])
def index():
    return render_template(
        "index.html",
        model_choices=MODEL_CHOICES,
        reasoning_choices=REASONING_CHOICES,
        model_catalog=MODEL_CATALOG,
        default_model=DEFAULT_MODEL,
        default_reasoning=DEFAULT_REASONING,
        mock_default=MOCK_DEFAULT,
        server_key_available=api_keys.server_key() is not None,
        key_ttl_hours=api_keys.KEY_TTL_HOURS,
        rag_available=rag.available(),  # RAG hook
        rag_default=rag.default_on(),
        notice_text=NOTICE_TEXT,
        # What the "Load demo" button fills in: a fictional case, its context
        # documents and a generic panel.
        demo={
            "scenario": mock_fixtures.SCENARIO,
            "panel": mock_fixtures.DEMO_PANEL,
            "documents": mock_fixtures.DEMO_DOCUMENTS,
            "reviewer": mock_fixtures.DEMO_REVIEWER,
        },
    )


def _read_upload(file_storage) -> tuple[str, bytes]:
    """(extracted text, original bytes). Raises ExtractError naming the file."""
    raw = file_storage.read()
    return extract_text(file_storage.filename, raw), raw


def _collect_scenario() -> tuple[str, list[dict]]:
    """Scenario = the textarea text plus the text of any uploaded scenario files."""
    parts = []
    text = (request.form.get("scenario") or "").strip()
    if text:
        parts.append(text)
    files = []
    for f in request.files.getlist("scenario_file"):
        if not f or not f.filename:
            continue
        body, raw = _read_upload(f)
        if not body:
            continue
        parts.append(f"=== Scenario file: {f.filename} ===\n{body}")
        files.append({
            "filename": f.filename,
            "bytes": len(raw),
            "chars": len(body),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "_bytes": raw,  # written to <run>/uploads/ when the run starts
        })
    return "\n\n".join(parts), files


CONTEXT_CATEGORIES = {
    "system_spec": "System specs",
    "source_evidence": "Source/evidence files",
    "policy_or_framework": "Official frameworks/checklists",
    "stakeholder_context": "Stakeholder/context notes",
    "technical_artifact": "Technical artifacts",
    "other": "Other supporting material",
}


def _make_context_document(
    doc_id: str,
    category: str,
    title: str,
    filename: str,
    content: str,
) -> dict:
    category = category if category in CONTEXT_CATEGORIES else "other"
    title = (title or filename or doc_id).strip()
    return {
        "id": doc_id,
        "category": category,
        "title": title,
        "filename": filename or "",
        "content": content,
        "chars": len(content),
    }


def _collect_context_documents() -> tuple[list[dict], str, list[dict]]:
    docs: list[dict] = []
    report: list[dict] = []

    def next_id() -> str:
        return f"ctx_{len(docs) + 1:03d}"

    upload_fields = [
        ("system_files", "system_spec"),
        ("context_system_spec", "system_spec"),
        ("context_source_evidence", "source_evidence"),
        ("context_policy_or_framework", "policy_or_framework"),
        ("context_stakeholder_context", "stakeholder_context"),
        ("context_technical_artifact", "technical_artifact"),
        ("context_other", "other"),
    ]
    for field, category in upload_fields:
        for f in request.files.getlist(field):
            if not f or not f.filename:
                continue
            body, raw = _read_upload(f)
            if not body:
                continue
            doc = _make_context_document(next_id(), category, f.filename, f.filename, body)
            doc["file_sha256"] = hashlib.sha256(raw).hexdigest()
            doc["_bytes"] = raw  # written to <run>/uploads/ when the run starts
            docs.append(doc)
            report.append({
                "id": doc["id"],
                "category": category,
                "name": f.filename,
                "chars": len(body),
            })

    paste_categories = request.form.getlist("context_paste_category")
    paste_titles = request.form.getlist("context_paste_title")
    paste_bodies = request.form.getlist("context_paste_body")
    for i, body in enumerate(paste_bodies):
        content = (body or "").strip()
        if not content:
            continue
        category = (paste_categories[i] if i < len(paste_categories) else "other").strip()
        title = (paste_titles[i] if i < len(paste_titles) else "").strip() or f"Pasted context {len(docs) + 1}"
        doc = _make_context_document(next_id(), category, title, "", content)
        docs.append(doc)
        report.append({
            "id": doc["id"],
            "category": category,
            "name": title,
            "chars": len(content),
        })

    system_spec = "\n\n".join(
        f"=== {d['title']} ===\n{d['content']}"
        for d in docs
        if d["category"] == "system_spec"
    )
    return docs, system_spec, report


@app.route("/run", methods=["POST"])
def create_run():
    try:
        scenario, scenario_files = _collect_scenario()
        context_documents, system_spec, file_report = _collect_context_documents()
    except ExtractError as e:
        return f"Could not read an uploaded file: {e}", 400
    if not scenario:
        return "Give the scenario as text or upload a scenario file.", 400
    lead_reviewer = (request.form.get("lead_reviewer") or "").strip()
    if not lead_reviewer:
        return "Lead reviewer name is required: every human decision is recorded under a name.", 400

    types = request.form.getlist("expert_type")
    names = request.form.getlist("expert_name")
    descriptions = request.form.getlist("expert_tool_description")
    responsibilities = request.form.getlist("expert_responsibilities")
    roles = request.form.getlist("expert_role")
    row_models = request.form.getlist("expert_model")
    row_efforts = request.form.getlist("expert_reasoning")

    # Section 4's default model, used for any expert row that sends none.
    domain_model, domain_reasoning, err = resolve_model_pair(
        request.form.get("domain_model") or DEFAULT_MODEL,
        request.form.get("domain_reasoning")
        if "domain_reasoning" in request.form else DEFAULT_REASONING,
    )
    if err:
        return f"Default domain model: {err}", 400

    agents_config = []
    for i, t in enumerate(types):
        name = (names[i] if i < len(names) else "").strip()
        tool_description = (descriptions[i] if i < len(descriptions) else "").strip()
        if not name:
            return f"Expert #{i+1}: name is required.", 400
        if not tool_description:
            return f"Expert #{i+1} ({name}): tool description is required.", 400

        row_model = (row_models[i] if i < len(row_models) else "").strip()
        if row_model:
            row_effort = row_efforts[i] if i < len(row_efforts) else None
        else:
            row_model, row_effort = domain_model, domain_reasoning
        row_model, row_effort, err = resolve_model_pair(row_model, row_effort)
        if err:
            return f"Expert #{i+1} ({name}): {err}", 400

        if t == "llm":
            resp = (responsibilities[i] if i < len(responsibilities) else "").strip()
            if not resp:
                return f"Expert #{i+1} ({name}): responsibilities are required.", 400
            agents_config.append({
                "type": "llm",
                "name": name,
                "tool_description": tool_description,
                "responsibilities": resp,
                "model": row_model,
                "reasoning_effort": row_effort,
            })
        elif t == "human":
            role = (roles[i] if i < len(roles) else "").strip()
            if not role:
                return f"Expert #{i+1} ({name}): role is required.", 400
            agents_config.append({
                "type": "human",
                "name": name,
                "tool_description": tool_description,
                "role": role,
                "model": row_model,
                "reasoning_effort": row_effort,
            })

    if not agents_config:
        return "At least one expert is required.", 400

    mock = (request.form.get("mock_mode") or "").strip().lower() in {"1", "on", "true", "yes"}
    use_rag = rag.available() and (request.form.get("rag_mode") or "").strip().lower() in {"1", "on", "true", "yes"}  # RAG hook

    # Bring-your-own-key. A live run uses the key entered on the Setup page,
    # else the server's OPENAI_API_KEY. A public server has none, so there the
    # visitor's key is required. An entered key is checked now (a bad key
    # fails here, not minutes into the run) and is never logged or recorded.
    form_key = api_keys.clean_form_key(request.form.get("openai_api_key"))
    if mock:
        form_key = None  # a demo run makes no API call and never holds a key
    elif form_key is None and api_keys.server_key() is None:
        return ("Enter your OpenAI API key (section 5) to start a live run, or tick Demo mode "
                "to try the workflow without one."), 400
    elif form_key is not None:
        models = {FRAMEWORK_MODEL, *(a["model"] for a in agents_config)}
        problem = api_keys.verify_key(form_key, models)
        if problem:
            return problem, 400

    run = registry.create(
        scenario=scenario,
        agents_config=agents_config,
        system_spec=system_spec,
        context_documents=context_documents,
        domain_model=domain_model,
        domain_reasoning=domain_reasoning,
        lead_reviewer=lead_reviewer,
        mock=mock,
        rag=use_rag,
        scenario_files=scenario_files,
        api_key=form_key,
    )
    registry.append_log(run.id, f"[SETUP] Lead reviewer: {lead_reviewer}")
    if form_key:
        registry.append_log(run.id, "[SETUP] OpenAI API key: the reviewer's own (held in memory for "
                                    "this run only; not recorded).")
    for sf in scenario_files:
        registry.append_log(run.id, f"[SETUP] Scenario file: {sf['filename']} — {sf['chars']} chars")
    if use_rag:
        registry.append_log(run.id, "[RAG] Document search on: files are indexed when the run starts.")
    if mock:
        registry.append_log(
            run.id, "[DEMO] Demo run: the answers are prewritten examples; no model is called."
        )

    if file_report:
        for r in file_report:
            registry.append_log(
                run.id,
                f"[CONTEXT] {r['id']} | {r['category']} | {r['name']} — {r['chars']} chars",
            )
        registry.append_log(
            run.id,
            f"[CONTEXT] captured {len(context_documents)} document(s); "
            f"system_spec compatibility text has {len(system_spec)} chars.",
        )
    else:
        registry.append_log(
            run.id,
            "[CONTEXT] No supporting context documents attached. Agents will use the scenario only.",
        )

    threading.Thread(target=run_audit, args=(run.id,), daemon=True).start()
    return redirect(url_for("run_page", run_id=run.id))


@app.route("/run/<run_id>", methods=["GET"])
def run_page(run_id):
    run = registry.get(run_id)
    if run is None:
        return "Run not found.", 404
    return render_template(
        "run.html",
        run_id=run_id,
        scenario=run.scenario,
        lead_reviewer=run.lead_reviewer,
        mock=run.mock,
        demo_examples=mock_fixtures.SEVERITY_EXAMPLES if run.mock else None,
        min_reason_chars=MIN_REASON_CHARS,
        hleg_requirements=HLEG_REQUIREMENTS,
        notice_text=NOTICE_TEXT,
    )


@app.route("/run/<run_id>/status", methods=["GET"])
def run_status(run_id):
    offset = int(request.args.get("logs_offset", 0))
    snap = registry.snapshot(run_id, logs_offset=offset)
    if snap is None:
        return jsonify({"error": "Run not found."}), 404
    return jsonify(snap)


@app.route("/run/<run_id>/human_answer", methods=["POST"])
def run_human_answer(run_id):
    answer = (request.json or {}).get("answer", "").strip() if request.is_json else (request.form.get("answer") or "").strip()
    if not answer:
        return jsonify({"ok": False, "error": "Empty answer."}), 400
    ok = registry.deliver_human_answer(run_id, answer)
    if not ok:
        return jsonify({"ok": False, "error": "Run is not awaiting human input."}), 409
    return jsonify({"ok": True})


@app.route("/run/<run_id>/severity", methods=["POST"])
def run_severity(run_id):
    """Persist reviewer-assigned severities with reasons; write enriched_output.json.

    Accepts JSON:
        {"reviewer": "Name",
         "decisions": {"1": {"severity": "High", "reason": "..."}, ...}}
    Flag indices are 1-based to match the UI. Every flag needs a severity and
    a reason of at least MIN_REASON_CHARS characters.
    """
    payload = request.get_json(silent=True) or {}
    reviewer = (payload.get("reviewer") or "").strip()
    decisions = payload.get("decisions") or {}
    if not isinstance(decisions, dict) or not decisions:
        return jsonify({"ok": False, "error": "No severity decisions provided."}), 400

    run = registry.get(run_id)
    if run is None:
        return jsonify({"ok": False, "error": "Run not found."}), 404
    if run.state != "done":
        return jsonify({"ok": False, "error": "Run is not done yet."}), 409

    ok, msg = registry.apply_severities(run_id, reviewer, decisions)
    if not ok:
        return jsonify({"ok": False, "error": msg}), 400

    enriched_path = _write_enriched(run)
    registry.mark_phase_time(run_id, "severities_saved_at")
    write_provenance(run)
    registry.append_log(run_id, f"[SEVERITY] Saved by {reviewer}; provenance updated.")

    return jsonify({"ok": True, "enriched_path": enriched_path, "final_output": run.final_output})


def _write_enriched(run) -> str | None:
    if not run.output_path:
        return None
    out_dir = os.path.dirname(run.output_path)
    if not os.path.isdir(out_dir):
        return None
    enriched_path = os.path.join(out_dir, "enriched_output.json")
    with open(enriched_path, "w") as f:
        json.dump(run.final_output, f, indent=2)
    return enriched_path


@app.route("/run/<run_id>/flags/add", methods=["POST"])
def run_add_flag(run_id):
    """Reviewer enters a concern no agent raised, rated like any other flag.

    Accepts JSON: {reviewer, flag_description, evidence, hleg_requirement (1-7),
    hleg_note?, severity, reason}.
    """
    payload = request.get_json(silent=True) or {}
    run = registry.get(run_id)
    if run is None:
        return jsonify({"ok": False, "error": "Run not found."}), 404
    ok, msg, index = registry.add_reviewer_flag(
        run_id,
        reviewer=payload.get("reviewer"),
        flag_description=payload.get("flag_description"),
        evidence=payload.get("evidence"),
        hleg_requirement=payload.get("hleg_requirement"),
        hleg_note=payload.get("hleg_note"),
        severity=payload.get("severity"),
        reason=payload.get("reason"),
    )
    if not ok:
        return jsonify({"ok": False, "error": msg}), 400
    _write_enriched(run)
    write_provenance(run)
    registry.append_log(
        run_id, f"[FLAG ADDED] #{index} by {payload.get('reviewer')}; provenance updated."
    )
    return jsonify({"ok": True, "flag_index": index, "final_output": run.final_output})


# ---------------------------------------------------------------------------
# Path gate routes
# ---------------------------------------------------------------------------


def _reviewer_from(payload: dict) -> str:
    return (payload.get("reviewer") or "").strip()


def _path_ids(paths_output: dict | None) -> list[int]:
    return [p.get("id") for p in ((paths_output or {}).get("final_paths") or [])]


def _paths_shown_at(run) -> str | None:
    """When the path set the reviewer is deciding on was generated."""
    return run.paths_versions[-1]["generated_at"] if run.paths_versions else None


@app.route("/run/<run_id>/paths/start", methods=["POST"])
def paths_start(run_id):
    run = registry.get(run_id)
    if run is None:
        return jsonify({"ok": False, "error": "Run not found."}), 404
    if run.state != "done":
        return jsonify({"ok": False, "error": "Phase 1 must finish first."}), 409
    if run.final_output is None:
        return jsonify({"ok": False, "error": "No enriched output available."}), 409
    complete, msg = registry.severities_complete(run_id)
    if not complete:
        return jsonify({"ok": False, "error": msg}), 409
    if run.path_phase_state not in ("idle", "error"):
        return jsonify({"ok": False, "error": f"Path phase already {run.path_phase_state}."}), 409
    threading.Thread(target=run_paths_phase, args=(run.id,), daemon=True).start()
    return jsonify({"ok": True})


@app.route("/run/<run_id>/paths/refine", methods=["POST"])
def paths_refine(run_id):
    payload = request.get_json(silent=True) or {}
    reviewer = _reviewer_from(payload)
    deleted_ids = payload.get("deleted_ids") or []
    comments = payload.get("comments") or {}
    free_text = payload.get("free_text") or ""

    run = registry.get(run_id)
    if run is None:
        return jsonify({"ok": False, "error": "Run not found."}), 404
    if not reviewer:
        return jsonify({"ok": False, "error": "Reviewer name is required."}), 400
    if run.path_phase_state != "awaiting_feedback":
        return jsonify({"ok": False, "error": "Path phase is not awaiting feedback."}), 409

    message = format_refine_message(deleted_ids, comments, free_text)
    # Capture what the reviewer was looking at before the worker wakes up.
    decision = {
        "gate": "paths",
        "action": "refine",
        "reviewer": reviewer,
        "round": 1 + sum(
            1 for d in run.decision_log if d.get("gate") == "paths" and d.get("action") == "refine"
        ),
        "path_set_version": len(run.paths_versions),
        "shown_at": _paths_shown_at(run),
        "paths_shown": _path_ids(run.paths_output),
        "deleted_ids": list(deleted_ids),
        "comments": {str(k): v for k, v in comments.items() if (v or "").strip()},
        "free_text": free_text.strip(),
        "message_sent_to_agent": message,
    }
    ok = registry.deliver_path_feedback(run_id, kind="refine", message=message)
    if not ok:
        return jsonify({"ok": False, "error": "Could not deliver feedback."}), 409
    registry.log_decision(run_id, decision)
    write_provenance(run)
    return jsonify({"ok": True})


@app.route("/run/<run_id>/paths/proceed", methods=["POST"])
def paths_proceed(run_id):
    payload = request.get_json(silent=True) or {}
    reviewer = _reviewer_from(payload)
    kept_paths = payload.get("kept_paths") or None
    free_text = payload.get("free_text") or ""

    run = registry.get(run_id)
    if run is None:
        return jsonify({"ok": False, "error": "Run not found."}), 404
    if not reviewer:
        return jsonify({"ok": False, "error": "Reviewer name is required."}), 400
    if run.path_phase_state != "awaiting_feedback":
        return jsonify({"ok": False, "error": "Path phase is not awaiting feedback."}), 409

    shown = _path_ids(run.paths_output)
    kept_ids = [p.get("id") for p in kept_paths] if kept_paths else list(shown)
    message = format_proceed_message(kept_paths, free_text)
    decision = {
        "gate": "paths",
        "action": "proceed",
        "reviewer": reviewer,
        "path_set_version": len(run.paths_versions),
        "shown_at": _paths_shown_at(run),
        "paths_shown": shown,
        "kept_ids": kept_ids,
        "dropped_ids": [i for i in shown if i not in kept_ids],
        "free_text": free_text.strip(),
        "message_sent_to_agent": message,
    }
    ok = registry.deliver_path_feedback(run_id, kind="proceed", message=message)
    if not ok:
        return jsonify({"ok": False, "error": "Could not deliver feedback."}), 409
    registry.log_decision(run_id, decision)
    write_provenance(run)
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Manuscript gate routes
# ---------------------------------------------------------------------------


def _stale_version_error(run, payload: dict):
    """Refuse a decision made on a manuscript version that is no longer current."""
    seen = payload.get("version")
    current = len(run.recommendations_versions)
    if seen is not None and str(seen) != str(current):
        return jsonify({
            "ok": False,
            "error": f"You were looking at version {seen}, but version {current} is now current. Review it first.",
        }), 409
    return None


def _manuscript_decision_base(run, reviewer: str, action: str) -> dict:
    versions = run.recommendations_versions
    return {
        "gate": "manuscript",
        "action": action,
        "reviewer": reviewer,
        "manuscript_version": len(versions),
        "shown_at": versions[-1]["generated_at"] if versions else None,
    }


@app.route("/run/<run_id>/recommendations/accept", methods=["POST"])
def recommendations_accept(run_id):
    payload = request.get_json(silent=True) or {}
    reviewer = _reviewer_from(payload)
    note = (payload.get("note") or "").strip()
    run = registry.get(run_id)
    if run is None:
        return jsonify({"ok": False, "error": "Run not found."}), 404
    if not reviewer:
        return jsonify({"ok": False, "error": "Reviewer name is required."}), 400
    if run.recommendations_phase_state != "awaiting_acceptance":
        return jsonify({"ok": False, "error": "The manuscript is not awaiting a decision."}), 409
    stale = _stale_version_error(run, payload)
    if stale:
        return stale
    decision = _manuscript_decision_base(run, reviewer, "accept")
    decision["note"] = note
    if not registry.deliver_recs_decision(run_id, "accept"):
        return jsonify({"ok": False, "error": "Could not record the decision."}), 409
    registry.log_decision(run_id, decision)
    write_provenance(run)
    return jsonify({"ok": True})


@app.route("/run/<run_id>/recommendations/send_back", methods=["POST"])
def recommendations_send_back(run_id):
    payload = request.get_json(silent=True) or {}
    reviewer = _reviewer_from(payload)
    instructions = (payload.get("instructions") or "").strip()
    run = registry.get(run_id)
    if run is None:
        return jsonify({"ok": False, "error": "Run not found."}), 404
    if not reviewer:
        return jsonify({"ok": False, "error": "Reviewer name is required."}), 400
    if len(instructions) < MIN_REASON_CHARS:
        return jsonify({
            "ok": False,
            "error": f"Write instructions of at least {MIN_REASON_CHARS} characters saying what to change.",
        }), 400
    if run.recommendations_phase_state != "awaiting_acceptance":
        return jsonify({"ok": False, "error": "The manuscript is not awaiting a decision."}), 409
    stale = _stale_version_error(run, payload)
    if stale:
        return stale
    message = format_send_back_message(instructions)
    decision = _manuscript_decision_base(run, reviewer, "send_back")
    decision.update({"instructions": instructions, "message_sent_to_agent": message})
    if not registry.deliver_recs_decision(run_id, "send_back", message):
        return jsonify({"ok": False, "error": "Could not record the decision."}), 409
    registry.log_decision(run_id, decision)
    write_provenance(run)
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Provenance record and PDF report (always written; cannot be switched off)
# ---------------------------------------------------------------------------


def _load_prov_or_404(run_id):
    prov = load_provenance(registry.get(run_id), run_id)
    if prov is None:
        return None, (jsonify({"ok": False, "error": "No provenance record for this run yet."}), 404)
    return prov, None


@app.route("/run/<run_id>/provenance.json", methods=["GET"])
def run_provenance_json(run_id):
    prov, err = _load_prov_or_404(run_id)
    if err:
        return err
    body = json.dumps(prov, indent=2, ensure_ascii=False, default=str)
    return Response(
        body,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="auditloop_{run_id}_provenance.json"'},
    )


@app.route("/run/<run_id>/provenance_summary", methods=["GET"])
def run_provenance_summary(run_id):
    prov, err = _load_prov_or_404(run_id)
    if err:
        return err
    return jsonify({"ok": True, "summary": provenance_summary(prov)})


@app.route("/run/<run_id>/report.pdf", methods=["GET"])
def run_report_pdf(run_id):
    prov, err = _load_prov_or_404(run_id)
    if err:
        return err
    pdf = render_provenance_pdf(prov)
    return Response(
        pdf,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="auditloop_{run_id}_report.pdf"'},
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
