"""Render a provenance record (provenance.json) as a PDF report.

The PDF is a rendering of exactly the same JSON the run saves: it opens with
the notice and the provenance block, then the recommendations manuscript,
then the record behind it (flags with severities and reasons, final paths,
decision log, model calls, raw expert analyses).
"""

from __future__ import annotations

import io
import json
import os
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from web_framework_expanded import rag  # RAG hook (optional package)


# ---------------------------------------------------------------------------
# Fonts: use DejaVu when present so LLM text (dashes, quotes, non-Latin
# script) renders; otherwise fall back to Helvetica.
# ---------------------------------------------------------------------------

_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/DejaVuSans.ttf",
]


def _register_fonts() -> tuple[str, str]:
    for regular in _FONT_CANDIDATES:
        bold = regular.replace("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")
        if os.path.exists(regular) and os.path.exists(bold):
            try:
                pdfmetrics.registerFont(TTFont("AL-Regular", regular))
                pdfmetrics.registerFont(TTFont("AL-Bold", bold))
                return "AL-Regular", "AL-Bold"
            except Exception:
                break
    return "Helvetica", "Helvetica-Bold"


FONT, FONT_BOLD = _register_fonts()

_base = getSampleStyleSheet()
S = {
    "title": ParagraphStyle("t", parent=_base["Title"], fontName=FONT_BOLD, fontSize=18, leading=22, alignment=TA_LEFT),
    "h1": ParagraphStyle("h1", parent=_base["Heading1"], fontName=FONT_BOLD, fontSize=14, leading=18, spaceBefore=10, spaceAfter=6),
    "h2": ParagraphStyle("h2", parent=_base["Heading2"], fontName=FONT_BOLD, fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4),
    "h3": ParagraphStyle("h3", parent=_base["Heading3"], fontName=FONT_BOLD, fontSize=10, leading=13, spaceBefore=6, spaceAfter=2),
    "body": ParagraphStyle("b", parent=_base["BodyText"], fontName=FONT, fontSize=9, leading=12),
    "small": ParagraphStyle("s", parent=_base["BodyText"], fontName=FONT, fontSize=7.5, leading=9.5),
    "cell": ParagraphStyle("c", parent=_base["BodyText"], fontName=FONT, fontSize=8, leading=10),
    "cellb": ParagraphStyle("cb", parent=_base["BodyText"], fontName=FONT_BOLD, fontSize=8, leading=10),
    "notice": ParagraphStyle("n", parent=_base["BodyText"], fontName=FONT_BOLD, fontSize=9.5, leading=12.5,
                             textColor=colors.HexColor("#7a1f1f")),
    "mono": ParagraphStyle("m", parent=_base["BodyText"], fontName=FONT, fontSize=7.5, leading=9.5),
}

_GRID = TableStyle([
    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8bcc6")),
    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef0f5")),
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("LEFTPADDING", (0, 0), (-1, -1), 4),
    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ("TOPPADDING", (0, 0), (-1, -1), 3),
    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
])

_KV = TableStyle([
    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8bcc6")),
    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f4f5f8")),
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("LEFTPADDING", (0, 0), (-1, -1), 4),
    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
])

PAGE_W = A4[0] - 30 * mm


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _t(value: Any) -> str:
    """Escape any value for a reportlab Paragraph, keeping line breaks."""
    if value is None:
        return "—"
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(v) for v in value) if value else "—"
    elif isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    elif isinstance(value, bool):
        value = "yes" if value else "no"
    return escape(str(value)).replace("\n", "<br/>")


def P(text: Any, style: str = "body") -> Paragraph:
    return Paragraph(_t(text), S[style])


def RP(markup: str, style: str = "body") -> Paragraph:
    """Paragraph from pre-built (already escaped) markup."""
    return Paragraph(markup, S[style])


def _kv_table(rows: list[tuple[str, Any]], key_w: float = 48 * mm) -> Table:
    data = [[P(k, "cellb"), P(v, "cell")] for k, v in rows]
    t = Table(data, colWidths=[key_w, PAGE_W - key_w])
    t.setStyle(_KV)
    return t


def _grid(header: list[str], rows: list[list[Any]], widths: list[float]) -> Table:
    data = [[P(h, "cellb") for h in header]]
    data += [[P(c, "cell") for c in r] for r in rows]
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(_GRID)
    return t


def _bullets(items: list[Any] | None) -> list[Paragraph]:
    return [RP(f"• {_t(i)}") for i in (items or [])] or [P("—")]


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


def _manuscript_line(prov: dict) -> str:
    m = (prov.get("gate_statistics") or {}).get("manuscript_acceptance") or {}
    if m.get("decision") == "accepted":
        line = (f"Accepted by {m.get('accepted_by')} at {m.get('accepted_at')} "
                f"(version {m.get('accepted_version')})")
    else:
        line = "Not yet accepted"
    return f"{line}; sent back {m.get('send_backs', 0)} time(s)"


def _provenance_block(prov: dict) -> list:
    run = prov.get("run") or {}
    setup = prov.get("setup") or {}
    stats = prov.get("gate_statistics") or {}
    models = prov.get("models") or {}
    out = [P("Provenance record", "h1")]

    out.append(_kv_table([
        ("Run ID", run.get("run_id")),
        ("Record status", prov.get("status")),
        ("Run created (UTC)", run.get("created_at")),
        ("Record generated (UTC)", prov.get("generated_at")),
        ("Lead reviewer", run.get("lead_reviewer")),
        ("Manuscript decision", _manuscript_line(prov)),
        ("Human domain expert took part", prov.get("human_domain_expert_participated")),
        ("Frameworks supplied", [f.get("title") for f in setup.get("frameworks_supplied") or []] or "none uploaded"),
        ("Consolidation layer", setup.get("consolidation_layer")),
        ("Prompt templates (SHA-256)", (setup.get("prompt_templates") or {}).get("combined_sha256")),
        ("Model snapshots used", models.get("all_snapshots_used") or "not captured"),
        ("Document search (RAG)", rag.summary_line(prov.get("rag")) or "off"),  # RAG hook
        ("Schema version", prov.get("schema_version")),
    ]))

    out.append(P("Panel", "h2"))
    panel_rows = []
    for p in prov.get("panel") or []:
        if p.get("kind") == "human":
            model = f"(human; relay: {p.get('relay_model') or '—'})"
            effort = p.get("relay_reasoning_effort")
        else:
            model, effort = p.get("model"), p.get("reasoning_effort")
        name = p.get("name")
        if p.get("status") in ("failed", "not consulted"):
            name = f"{name} — {p['status'].upper()}: no analysis in this audit"
        panel_rows.append([name, p.get("kind"), model or "—",
                           effort or "n/a (not a reasoning model)" if model else "—"])
    out.append(_grid(["Domain expert", "Human / LLM", "Model", "Reasoning"], panel_rows,
                     [PAGE_W * 0.42, PAGE_W * 0.16, PAGE_W * 0.24, PAGE_W * 0.18]))

    out.append(P("Gate statistics", "h2"))
    deletions = stats.get("path_deletions") or {}
    rej = stats.get("rejections_with_reason") or {}
    ret = stats.get("returns_for_rescoping") or {}
    out.append(_kv_table([
        ("Flags", stats.get("flags")),
        ("Flags added by reviewers", (stats.get("reviewer_added_flags") or {}).get("count")),
        ("Severities set (by level)", stats.get("severities_by_level")),
        ("Severities set (by reviewer)", stats.get("severities_by_reviewer")),
        ("Severity reasons recorded", stats.get("severity_reasons_recorded")),
        ("Severity revisions", stats.get("severity_revisions")),
        ("Human domain expert answers", stats.get("human_domain_expert_answers")),
        ("Path edits (per-path comments)", (stats.get("path_edits") or {}).get("per_path_comments")),
        ("Revision instructions", stats.get("revision_instructions")),
        ("Regenerations", stats.get("regenerations")),
        ("Acceptances (paths kept)", stats.get("acceptances")),
        ("Path deletions (no reason required)", deletions.get("count")),
        ("Rejections with reason", f"{rej.get('count', 0)} (control available: {_t(rej.get('control_available'))})"),
        ("Returns for re-scoping", f"{ret.get('count', 0)} (control available: {_t(ret.get('control_available'))})"),
    ], key_w=62 * mm))
    out += _timing(prov)
    return out


def _recommendations(rec: dict | None) -> list:
    out = [P("Recommendations manuscript", "h1")]
    if not rec:
        out.append(P("The recommendations stage has not produced a manuscript yet."))
        return out
    for title, key in (("Executive summary", "executive_summary"),
                       ("Key findings", "key_findings"),
                       ("Implementation strategy (overall)", "implementation_strategy")):
        out += [P(title, "h2"), P(rec.get(key))]

    for item in rec.get("recommendations") or []:
        block = [P(f"{item.get('id', '')}  {item.get('title', '')}", "h2")]
        imp = item.get("implementation_strategy") or {}
        block += [RP(f"<b>Primary action:</b> {_t(imp.get('primary_action'))}"),
                  RP(f"<b>Responsible parties:</b> {_t(imp.get('responsible_parties'))}"),
                  P("Specific steps", "h3"), *_bullets(imp.get("specific_steps"))]
        pr = item.get("problem_resolution") or {}
        block += [P("Problem resolution", "h3"), RP("<b>Issues solved</b>"), *_bullets(pr.get("issues_solved")),
                  RP("<b>Expected benefits</b>"), *_bullets(pr.get("expected_benefits")),
                  RP(f"<b>Risk reduction:</b> {_t(pr.get('risk_reduction'))}")]
        ex = item.get("execution_plan") or {}
        block += [P("Execution plan", "h3"), RP("<b>0–30 days</b>"), *_bullets(ex.get("immediate_actions_30_days")),
                  RP("<b>3–6 months</b>"), *_bullets(ex.get("short_term_actions_3_6_months")),
                  RP("<b>Key milestones</b>"), *_bullets(ex.get("key_milestones"))]
        to = item.get("trade_off_analysis") or {}
        costs = to.get("costs") or {}
        block += [P("Trade-off analysis", "h3"), RP("<b>Benefits</b>"), *_bullets(to.get("benefits")),
                  RP(f"<b>Costs:</b> {_t(costs.get('time_investment'))} / {_t(costs.get('man_hours'))}"),
                  RP("<b>Risks</b>"), *_bullets(to.get("risks")),
                  RP("<b>Opportunity costs</b>"), *_bullets(to.get("opportunity_costs"))]
        ch = item.get("implementation_challenges") or {}
        block += [P("Implementation challenges", "h3"), RP("<b>Main obstacles</b>"), *_bullets(ch.get("main_obstacles")),
                  RP("<b>Strategies to overcome</b>"), *_bullets(ch.get("strategies_to_overcome")),
                  RP("<b>Warning signs</b>"), *_bullets(ch.get("warning_signs"))]
        out += block

    mp = rec.get("maintenance_plan") or {}
    mon = mp.get("regular_monitoring") or {}
    act = mp.get("ongoing_activities") or {}
    out += [P("Maintenance plan", "h2"),
            RP("<b>Monthly checks</b>"), *_bullets(mon.get("monthly_checks")),
            RP("<b>Quarterly reviews</b>"), *_bullets(mon.get("quarterly_reviews")),
            RP("<b>KPIs</b>"), *_bullets(mon.get("key_performance_indicators")),
            RP("<b>Training</b>"), *_bullets(act.get("training_needs")),
            RP("<b>Documentation updates</b>"), *_bullets(act.get("documentation_updates")),
            RP("<b>Compliance checks</b>"), *_bullets(act.get("compliance_checks"))]
    risk = rec.get("risk_management") or {}
    out.append(P("Risk management", "h2"))
    for r in risk.get("primary_risks") or []:
        out += [RP(f"<b>{_t(r.get('risk_description'))}</b>"),
                RP("<i>Early warning signs</i>"), *_bullets(r.get("early_warning_signs")),
                RP("<i>Quick response actions</i>"), *_bullets(r.get("quick_response_actions"))]
    cp = risk.get("contingency_planning") or {}
    out += [RP("<b>Alternative approaches</b>"), *_bullets(cp.get("alternative_approaches")),
            RP("<b>Emergency procedures</b>"), *_bullets(cp.get("emergency_procedures")),
            RP("<b>Key contacts</b>"), *_bullets(cp.get("key_contacts"))]
    return out


def _flags(prov: dict) -> list:
    orch = (prov.get("outputs") or {}).get("orchestrator_output_with_severities") or {}
    out = [P("Flags, severities and reasons", "h1")]
    if orch.get("scenario_title"):
        out.append(RP(f"<b>Scenario:</b> {_t(orch.get('scenario_title'))}"))
    flags = orch.get("ethical_flags") or []
    if not flags:
        out.append(P("No flags recorded yet."))
    for i, f in enumerate(flags, 1):
        out.append(KeepTogether([
            P(f"Flag {i}: {f.get('flag_description', '')}", "h3"),
            _kv_table([
                ("Raised by", (f"Reviewer {f.get('added_by')} (added at the severity gate, "
                               f"{f.get('added_at')})") if f.get("source") == "reviewer"
                 else f.get("source_expert")),
                ("HLEG mapping", f.get("hleg_mapping")),
                ("Evidence", f.get("evidence")),
                ("Severity", f.get("severity") or "not set"),
                ("Reviewer's reason", f.get("severity_reason") or "not recorded"),
                ("Set by / at (UTC)", f"{f.get('severity_set_by') or '—'} / {f.get('severity_set_at') or '—'}"),
            ], key_w=36 * mm),
        ]))
    return out


def _paths(prov: dict) -> list:
    outputs = prov.get("outputs") or {}
    final = outputs.get("final_paths")
    versions = outputs.get("path_versions") or []
    out = [P("Remediation paths", "h1")]
    shown = final or (versions[-1]["paths"] if versions else None)
    if not shown:
        out.append(P("No paths generated yet."))
        return out
    out.append(P(
        f"{'Final path set' if final else 'Latest path set (not yet finalised)'}; "
        f"{len(versions)} path set(s) generated in total — every version is in provenance.json.",
        "small",
    ))
    for p in shown.get("final_paths") or []:
        out += [P(f"Path {p.get('id')}: {p.get('name', '')}", "h3"), P(p.get("description")),
                RP(f"<b>Impact / complexity / timeline:</b> {_t(p.get('impact_level'))} / "
                   f"{_t(p.get('complexity_assessment'))} / {_t(p.get('implementation_timeline'))}"),
                RP(f"<b>Addresses:</b> {_t(p.get('addresses_flags'))}"),
                RP("<b>Key actions</b>"), *_bullets(p.get("key_implementation_actions"))]
    sg = shown.get("strategic_guidance") or {}
    if sg:
        out += [P("Strategic guidance", "h2"),
                RP(f"<b>Priority:</b> {_t(sg.get('priority_recommendation'))}"),
                RP(f"<b>Combined approach:</b> {_t(sg.get('combined_approach'))}"),
                RP(f"<b>Implementation considerations:</b> {_t(sg.get('implementation_considerations'))}")]
    return out


def _decision_log(prov: dict) -> list:
    out = [P("Decision log", "h1"),
           P("Every human decision in the order it was made. Times are UTC.", "small")]
    rows = []
    for d in prov.get("decision_log") or []:
        gate = d.get("gate")
        if gate == "severity":
            detail = (f"Flag {d.get('flag_index')}: {d.get('severity')} "
                      f"(was {d.get('previous_severity') or 'unset'}). Reason: {d.get('reason')}")
        elif gate == "paths" and d.get("action") == "refine":
            detail = (f"Round {d.get('round')}. Deleted: {d.get('deleted_ids') or 'none'}. "
                      f"Comments: {json.dumps(d.get('comments') or {}, ensure_ascii=False)}. "
                      f"Notes: {d.get('free_text') or '—'}")
        elif gate == "paths" and d.get("action") == "proceed":
            detail = (f"Kept: {d.get('kept_ids')}. Dropped: {d.get('dropped_ids') or 'none'}. "
                      f"Notes: {d.get('free_text') or '—'}")
        elif gate == "manuscript":
            detail = (f"Version {d.get('manuscript_version')}. "
                      + (f"Instructions: {d.get('instructions')}" if d.get("action") == "send_back"
                         else f"Note: {d.get('note') or '—'}"))
        elif gate == "flags":
            detail = f"Flag {d.get('flag_index')} added: {d.get('flag_description')} ({d.get('hleg_mapping')})"
        elif gate == "human_domain_expert":
            detail = f"Q: {d.get('question')}\nA: {d.get('answer')}"
        else:
            detail = json.dumps(d, ensure_ascii=False)
        rows.append([d.get("decided_at"), f"{gate} / {d.get('action')}", d.get("reviewer"), detail])
    if not rows:
        out.append(P("No human decisions recorded yet."))
        return out
    out.append(_grid(["Decided at", "Gate / action", "Reviewer", "Detail"], rows,
                     [PAGE_W * 0.17, PAGE_W * 0.15, PAGE_W * 0.14, PAGE_W * 0.54]))
    return out


def _fmt_secs(s: Any) -> str:
    if s is None:
        return "—"
    s = int(s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}h {m:02d}m {sec:02d}s" if h else (f"{m}m {sec:02d}s" if m else f"{sec}s")


def _timing(prov: dict) -> list:
    timing = (prov.get("gate_statistics") or {}).get("gate_timing") or {}
    out = [P("Time at each gate", "h2"), P(timing.get("note"), "small")]
    rows = [
        [v.get("label"), v.get("decisions"), _fmt_secs(v.get("elapsed_seconds")),
         _fmt_secs(v.get("median_seconds_to_decide")), _fmt_secs(v.get("max_seconds_to_decide"))]
        for k, v in timing.items() if isinstance(v, dict)
    ]
    out.append(_grid(["Gate", "Decisions", "First shown → last decision",
                      "Median per decision", "Longest"], rows,
                     [PAGE_W * 0.40, PAGE_W * 0.11, PAGE_W * 0.19, PAGE_W * 0.15, PAGE_W * 0.15]))
    return out


def _models(prov: dict) -> list:
    models = prov.get("models") or {}
    out = [P("Models and sampling", "h1"), P(models.get("capture_method"), "small")]
    rows = []
    for a in models.get("per_agent") or []:
        rows.append([
            a.get("agent"),
            a.get("role"),
            f"{a.get('configured_model')} / {a.get('configured_reasoning_effort') or '—'}",
            a.get("returned_model_snapshots") or "not captured",
            f"T={_t(a.get('returned_temperature'))}; top_p={_t(a.get('returned_top_p'))}; "
            f"passed: {a.get('temperature_passed')}",
            f"{a.get('calls')} calls; {a.get('input_tokens')} in / {a.get('output_tokens')} out",
        ])
    out.append(_grid(["Agent", "Role", "Configured model / effort", "Returned snapshot",
                      "Sampling", "Usage"], rows,
                     [PAGE_W * 0.18, PAGE_W * 0.13, PAGE_W * 0.16, PAGE_W * 0.17,
                      PAGE_W * 0.20, PAGE_W * 0.16]))
    return out


def _appendix(prov: dict) -> list:
    out = [P("Appendix: raw expert analyses", "h1")]
    analyses = (prov.get("outputs") or {}).get("expert_analyses") or {}
    if not analyses:
        out.append(P("No expert analyses saved."))
    for name, body in analyses.items():
        out += [P(name, "h2"), P(body, "mono")]
    setup = prov.get("setup") or {}
    out += [P("Appendix: setup", "h1"),
            _grid(["Context document", "Category", "Chars", "SHA-256"],
                  [[d.get("title"), d.get("category"), d.get("chars"), d.get("sha256")]
                   for d in setup.get("context_documents") or []] or [["none", "", "", ""]],
                  [PAGE_W * 0.33, PAGE_W * 0.17, PAGE_W * 0.08, PAGE_W * 0.42]),
            Spacer(1, 6),
            P("Prompt template hashes", "h3"),
            _grid(["Template", "SHA-256"],
                  [[k, v] for k, v in ((setup.get("prompt_templates") or {}).get("files") or {}).items()],
                  [PAGE_W * 0.35, PAGE_W * 0.65]),
            P("Model / reasoning pairs offered at setup", "h3"),
            _grid(["Model", "Reasoning efforts offered"],
                  [[m, ", ".join(e) or "not a reasoning model"]
                   for m, e in ((setup.get("model_catalog") or {}).get("models") or {}).items()]
                  or [["not recorded (record predates schema 1.1)", ""]],
                  [PAGE_W * 0.35, PAGE_W * 0.65]),
            P("Scenario", "h3"), P(setup.get("scenario"), "mono")]
    return out


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def render_provenance_pdf(prov: dict) -> bytes:
    buf = io.BytesIO()
    run_id = (prov.get("run") or {}).get("run_id", "")
    status = prov.get("status") or "in_progress"
    draft = status != "complete"
    notice = prov.get("notice") or ""
    mock = prov.get("mode") == "mock"

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT, 7)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(15 * mm, 10 * mm, f"Auditloop run {run_id} · {notice}"[:150])
        canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"Page {doc.page}")
        if draft:
            canvas.setFont(FONT_BOLD, 9)
            canvas.setFillColor(colors.HexColor("#b03030"))
            canvas.drawString(15 * mm, A4[1] - 10 * mm,
                              f"DRAFT — record status: {status}. The run is not complete.")
        if mock:
            canvas.setFont(FONT_BOLD, 9)
            canvas.setFillColor(colors.HexColor("#8a4b00"))
            canvas.drawRightString(A4[0] - 15 * mm, A4[1] - 10 * mm,
                                   "DEMO RUN: prewritten example answers; no model was called; not a review")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"Auditloop report {run_id}", author="Auditloop",
    )
    orch = (prov.get("outputs") or {}).get("orchestrator_output_with_severities") or {}
    story: list = [
        P(f"Auditloop report — {orch.get('scenario_title') or 'Untitled scenario'}", "title"),
        P(notice, "notice"),
        *([P(prov.get("mock_note") or "Demo run", "notice")] if mock else []),
        Spacer(1, 6),
        *_provenance_block(prov),
        PageBreak(),
        *_recommendations((prov.get("outputs") or {}).get("recommendations")),
        PageBreak(),
        *_flags(prov),
        PageBreak(),
        *_paths(prov),
        PageBreak(),
        *_decision_log(prov),
        Spacer(1, 8),
        *_models(prov),
        PageBreak(),
        *_appendix(prov),
    ]
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
