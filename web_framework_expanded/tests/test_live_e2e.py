"""LIVE end-to-end run: real OpenAI calls through every gate. COSTS MONEY.

    python -m web_framework_expanded.tests.test_live_e2e --yes            # cheap (default)
    python -m web_framework_expanded.tests.test_live_e2e --yes --full     # framework agents on gpt-5/high

What it exercises with real models:
  * scenario uploaded as a PDF (no typed text), context as DOCX + Markdown;
  * a mixed panel: gpt-5-mini/low, gpt-4.1-mini (no reasoning), and a human
    expert whose relay runs on gpt-5-nano/minimal (answered by this script);
  * RAG on: real OpenAI vector store, capped search_documents tool;
  * every gate: human answer, severities with reasons, a reviewer-added flag,
    path refine (delete + comment), proceed, manuscript send-back, accept;
  * the record: real model snapshots per agent, per-expert pairs, RAG log,
    vector store deleted after acceptance, provenance.json and the PDF.

--cheap (default) runs the three framework agents on gpt-5-mini/low instead of
gpt-5/high to keep the cost down; provenance records what was used. Checks
marked WARN are model behaviour (worth reading, not failures); FAIL is a
broken mechanism. Output: web_framework_expanded/outputs_live_test/.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(PKG, "outputs_live_test")

import web_framework_expanded.agents_runtime.builder as builder  # noqa: E402
import web_framework_expanded.agents_runtime.runner as runner  # noqa: E402
import web_framework_expanded.provenance as provmod  # noqa: E402
from web_framework_expanded.app import app  # noqa: E402  (loads .env)
from web_framework_expanded.report_pdf import render_provenance_pdf  # noqa: E402
from web_framework_expanded.run_registry import registry  # noqa: E402

REVIEWER = "Live Test Reviewer"
PHASE_TIMEOUT = 1200  # seconds per phase
c = app.test_client()
WARNINGS: list[str] = []
STEP = [0]


def step(title: str) -> None:
    STEP[0] += 1
    print(f"\n[{STEP[0]:02d}] {title}", flush=True)


def ok(cond, msg: str) -> None:
    if not cond:
        print(f"   FAIL  {msg}", flush=True)
        sys.exit(1)
    print(f"   ok    {msg}", flush=True)


def warn(cond, msg: str) -> None:
    if cond:
        print(f"   ok    {msg}", flush=True)
    else:
        WARNINGS.append(msg)
        print(f"   WARN  {msg}", flush=True)


# ---------------------------------------------------------------------------
# Inputs: a short fictional scenario; key facts only in the context files,
# so the agents have a reason to search.
# ---------------------------------------------------------------------------

SCENARIO = [
    "Scenario: RepairRank at Northbridge Housing (fictional).",
    "Northbridge Housing, a city agency, uses RepairRank, an AI model, to score",
    "tenants' free-text repair requests and order the repair queue.",
    "In March, a tenant reported 'a funny smell near the cooker, probably nothing'.",
    "RepairRank scored it as low priority. It was a gas leak and waited 11 days.",
    "Requests submitted by phone are typed in by call-centre staff in short form.",
    "Tenants are not told their score and cannot see why a request was ranked low.",
    "The agency wants to keep using RepairRank and asks for an ethics review.",
]

HANDBOOK = [
    "Northbridge Tenant Handbook (extract).",
    "Section 4.2 Appeals: a tenant whose repair request is closed or downgraded may",
    "appeal within 14 days to the Housing Ombudsman. The ombudsman has no access",
    "to RepairRank scores.",
    "Section 5.1 Emergencies: gas, electrical and flooding reports must be attended",
    "within 24 hours regardless of score.",
]

MODEL_CARD = """# RepairRank model card (extract)
- Trained on 41,000 repair tickets from 2019-2022, written by staff in formal language.
- Validation: requests written informally by tenants were scored 23% lower on average
  than staff-written requests describing the same fault.
- Safety keywords ("gas", "smell", "leak") raise the score only when they appear with
  the word "emergency".
- No evaluation was done on phone-transcribed requests.
"""

PANEL = [
    {"type": "llm", "name": "Safety Expert", "model": "o3", "reasoning_effort": "low",
     "tool_description": "Assesses physical safety risks and technical robustness of RepairRank.",
     "responsibilities": "Identify safety failures, their causes in the model or process, and missing safeguards."},
    {"type": "llm", "name": "Fairness Expert", "model": "gpt-4.1-mini", "reasoning_effort": "",
     "tool_description": "Assesses fairness, transparency and accountability of RepairRank.",
     "responsibilities": "Identify unequal treatment of tenant groups, opacity, and gaps in appeal or redress."},
    {"type": "human", "name": "Tenant Representative", "model": "gpt-5-nano", "reasoning_effort": "minimal",
     "tool_description": "A tenant union representative with first-hand knowledge of how tenants report repairs.",
     "role": "Tenant union representative"},
]

HUMAN_ANSWER = ("Older tenants and non-native speakers phone in rather than use the form, and staff "
                "shorten what they say. Nobody we know has used the ombudsman appeal; most did not "
                "know it existed.")


def make_pdf(lines: list[str]) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    cv = canvas.Canvas(buf)
    y = 780
    for line in lines:
        cv.drawString(60, y, line)
        y -= 16
    cv.save()
    return buf.getvalue()


def make_docx(lines: list[str]) -> bytes:
    import docx
    d = docx.Document()
    for line in lines:
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def form_data() -> dict:
    return {
        "scenario": "",
        "scenario_file": (io.BytesIO(make_pdf(SCENARIO)), "repairrank_scenario.pdf"),
        "context_policy_or_framework": (io.BytesIO(make_docx(HANDBOOK)), "tenant_handbook.docx"),
        "context_technical_artifact": (io.BytesIO(MODEL_CARD.encode()), "model_card.md"),
        "lead_reviewer": REVIEWER,
        "rag_mode": "1",
        "domain_model": "gpt-5-mini", "domain_reasoning": "low",
        "expert_type": [a["type"] for a in PANEL],
        "expert_name": [a["name"] for a in PANEL],
        "expert_tool_description": [a["tool_description"] for a in PANEL],
        "expert_responsibilities": [a.get("responsibilities", "") for a in PANEL],
        "expert_role": [a.get("role", "") for a in PANEL],
        "expert_model": [a["model"] for a in PANEL],
        "expert_reasoning": [a["reasoning_effort"] for a in PANEL],
    }


# ---------------------------------------------------------------------------


LOG_POS = {"n": 0}


def snap(run_id: str) -> dict:
    s = c.get(f"/run/{run_id}/status").get_json()
    run = registry.get(run_id)
    for line in run.logs[LOG_POS["n"]:]:
        print(f"      | {line[:160]}", flush=True)
    LOG_POS["n"] = len(run.logs)
    return s


def failed(s: dict) -> str | None:
    if s["state"] == "error":
        return f"audit error: {s.get('error')}"
    if s["path_phase_state"] == "error":
        return "path phase error"
    if s["recommendations_phase_state"] == "error":
        return "recommendations phase error"
    return None


def wait_for(run_id: str, pred, what: str, on_human=None) -> dict:
    end = time.time() + PHASE_TIMEOUT
    while time.time() < end:
        s = snap(run_id)
        err = failed(s)
        if err:
            ok(False, f"{err} while waiting for {what}")
        if on_human and s["state"] == "awaiting_human" and s.get("pending_human_request"):
            on_human(s["pending_human_request"])
            continue
        if pred(s):
            return s
        time.sleep(2)
    ok(False, f"timed out ({PHASE_TIMEOUT}s) waiting for {what}")


def prov(run_id: str) -> dict:
    return json.loads(c.get(f"/run/{run_id}/provenance.json").data)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="confirm: this makes paid API calls")
    ap.add_argument("--full", action="store_true", help="framework agents on gpt-5/high (costlier)")
    args = ap.parse_args()
    if not args.yes:
        print("This test makes real, paid OpenAI calls. Re-run with --yes.")
        sys.exit(2)
    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set (.env not found?).")
        sys.exit(2)

    os.makedirs(OUT_DIR, exist_ok=True)
    provmod.OUTPUTS_DIR = OUT_DIR
    runner.OUTPUTS_DIR = OUT_DIR
    if not args.full:
        for mod in (builder, runner, provmod):
            mod.FRAMEWORK_MODEL, mod.FRAMEWORK_REASONING = "gpt-5-mini", "low"
    fw = f"{builder.FRAMEWORK_MODEL}/{builder.FRAMEWORK_REASONING}"
    print(f"LIVE run · framework agents {fw} · outputs → {OUT_DIR}")

    # ------------------------------------------------------------------ 1
    step("Launch: scenario as PDF only, DOCX + MD context, mixed panel, RAG on")
    r = c.post("/run", data=form_data(), content_type="multipart/form-data")
    ok(r.status_code == 302, f"run launched ({r.status_code} {r.data[:200]!r})")
    run_id = r.headers["Location"].rstrip("/").split("/")[-1]
    run = registry.get(run_id)
    ok(not run.mock and run.rag, f"run {run_id}: live, RAG on")
    ok("Scenario file: repairrank_scenario.pdf" in run.scenario and "gas leak" in run.scenario,
       "scenario text extracted from the PDF")

    # ------------------------------------------------------------------ 2
    step("Phase 1: experts, RAG index, human expert (answered by this script)")
    asked = []

    def answer(req):
        asked.append(req)
        print(f"   ..    human question to {req.get('expert')}: {str(req.get('question'))[:200]}", flush=True)
        rr = c.post(f"/run/{run_id}/human_answer", json={"answer": HUMAN_ANSWER})
        ok(rr.status_code == 200, "human answer delivered")
        time.sleep(1)

    t0 = time.time()
    s = wait_for(run_id, lambda s: s["state"] == "done", "Phase 1", on_human=answer)
    print(f"   ..    Phase 1 took {time.time() - t0:.0f}s", flush=True)
    p = prov(run_id)
    rg = p["rag"]
    ok(rg["backend"] == "openai_vector_store", f"RAG backend = {rg['backend']} "
       f"(fallback: {rg.get('fallback_reason')})")
    files = rg["index"]["files"]
    ok(all(f["status"] == "completed" for f in files), f"{len(files)} files indexed by OpenAI: "
       + ", ".join(f"{f['uploaded_as']}={f['status']}" for f in files))
    vs_id = rg["index"]["vector_store_id"]
    warn(bool(asked), f"human expert was asked {len(asked)} question(s)")
    fails = s.get("expert_failures") or []
    ok(not fails, "no expert failed" + (f": {fails}" if fails else ""))
    flags = s["final_output"]["ethical_flags"]
    ok(len(flags) >= 1, f"{len(flags)} flags raised")
    warn(rg["totals"]["tool_calls"] >= 1, f"agents used search_documents in Phase 1 "
         f"({rg['totals']['tool_calls']} call(s), {rg['totals']['served_from_cache']} cached)")

    step("Real model capture and per-expert pairs")
    per = {a["agent"]: a for a in p["models"]["per_agent"]}
    for name, a in per.items():
        if a["calls"]:
            print(f"   ..    {name}: {a['returned_model_snapshots']} effort={a['returned_reasoning_effort']} "
                  f"calls={a['calls']} tokens in/out/reasoning={a['input_tokens']}/{a['output_tokens']}/{a['reasoning_tokens']}")
    ok(p["models"]["all_snapshots_used"] and "demo (no model called)" not in p["models"]["all_snapshots_used"],
       f"real snapshots captured: {p['models']['all_snapshots_used']}")
    ok(per["Orchestrator"]["calls"] >= 1, "Orchestrator calls captured")
    for e in PANEL:
        a = per.get(e["name"]) or {}
        if not a.get("calls"):
            WARNINGS.append(f"{e['name']} made no model call (the Orchestrator may not have consulted it)")
            print(f"   WARN  {e['name']} made no model call", flush=True)
            continue
        snaps = " ".join(a["returned_model_snapshots"])
        ok(e["model"] in snaps, f"{e['name']}: configured {e['model']} → served {a['returned_model_snapshots']}")
        want = e["reasoning_effort"] or None
        ok(a["returned_reasoning_effort"] in ([want], [None]) if want is None else want in a["returned_reasoning_effort"],
           f"{e['name']}: reasoning effort {a['returned_reasoning_effort']} (configured {want})")

    # ------------------------------------------------------------------ 3
    step("Severity gate + reviewer-added flag")
    levels = ["Critical", "High", "Medium", "Low"]
    decisions = {str(i + 1): {"severity": levels[min(i, 3)],
                              "reason": f"Live test: flag {i + 1} rated on the evidence quoted."}
                 for i in range(len(flags))}
    r = c.post(f"/run/{run_id}/severity", json={"reviewer": REVIEWER, "decisions": decisions})
    ok(r.status_code == 200, "severities saved with reasons")
    added = "Phone-transcribed requests were never evaluated, yet staff shorten them"
    r = c.post(f"/run/{run_id}/flags/add", json={
        "reviewer": REVIEWER, "flag_description": added,
        "evidence": "Model card: no evaluation on phone-transcribed requests", "hleg_requirement": 5,
        "severity": "High", "reason": "Older and non-native tenants rely on the phone route"})
    ok(r.status_code == 200, "reviewer flag added")

    # ------------------------------------------------------------------ 4
    step("Path gate: generate, refine (delete + comment), proceed")
    ok(c.post(f"/run/{run_id}/paths/start").status_code == 200, "path generation started")
    s = wait_for(run_id, lambda s: s["path_phase_state"] == "awaiting_feedback", "initial paths")
    paths = s["paths_output"]["final_paths"]
    ok(len(paths) >= 2, f"{len(paths)} paths: " + " | ".join(pp["name"][:50] for pp in paths))
    warn(any(added in (pp.get("addresses_flags") or []) or any(added[:30] in f for f in pp.get("addresses_flags") or [])
             for pp in paths), "the reviewer-added flag is listed in some path's addresses_flags")
    del_id, com_id = paths[-1]["id"], paths[0]["id"]
    comment = "Name the call-centre manager as owner and add a 30-day deadline"
    r = c.post(f"/run/{run_id}/paths/refine", json={
        "reviewer": REVIEWER, "deleted_ids": [del_id], "comments": {str(com_id): comment},
        "free_text": "Keep it affordable for a city agency."})
    ok(r.status_code == 200, f"refine sent (delete #{del_id}, comment on #{com_id})")
    s = wait_for(run_id, lambda s: s["path_phase_state"] == "awaiting_feedback"
                 and len(registry.get(run_id).paths_versions) >= 2, "revised paths")
    paths2 = s["paths_output"]["final_paths"]
    warn(all(pp["name"] != paths[-1]["name"] for pp in paths2), f"deleted path #{del_id} is gone")
    blob = json.dumps(paths2).lower()
    warn("call-centre manager" in blob or "call centre manager" in blob or "30-day" in blob or "30 day" in blob,
         "the per-path comment shows up in the revised paths")
    r = c.post(f"/run/{run_id}/paths/proceed", json={"reviewer": REVIEWER, "kept_paths": paths2})
    ok(r.status_code == 200, "proceed")

    # ------------------------------------------------------------------ 5
    step("Manuscript gate: v1, send back, v2, accept")
    s = wait_for(run_id, lambda s: s["recommendations_phase_state"] == "awaiting_acceptance", "manuscript v1")
    v1 = json.dumps(s["recommendations_output"])
    instr = "Add a named owner and a deadline to every recommendation."
    r = c.post(f"/run/{run_id}/recommendations/send_back",
               json={"reviewer": REVIEWER, "version": 1, "instructions": instr})
    ok(r.status_code == 200, "sent back with instructions")
    s = wait_for(run_id, lambda s: s["recommendations_phase_state"] == "awaiting_acceptance"
                 and s["recommendations_version"] == 2, "manuscript v2")
    retried = any("asking the agent once more" in l for l in registry.get(run_id).logs)
    warn(json.dumps(s["recommendations_output"]) != v1,
         "v2 differs from v1" + (" (after one automatic retry)" if retried else ""))
    ok(s["recommendations_unchanged"] == (json.dumps(s["recommendations_output"]) == v1),
       "an unchanged v2 is flagged to the reviewer (and only then)")
    r = c.post(f"/run/{run_id}/recommendations/accept", json={"reviewer": REVIEWER, "version": 1})
    ok(r.status_code == 409, "stale accept (v1) refused")
    r = c.post(f"/run/{run_id}/recommendations/accept", json={"reviewer": REVIEWER, "version": 2})
    ok(r.status_code == 200, "v2 accepted")
    # "done" is set the moment Accept is clicked (double-click guard); the
    # worker then removes the RAG index and writes the final record.
    wait_for(run_id, lambda s: any("Run complete." in l for l in registry.get(run_id).logs),
             "the worker to finish (clean-up + final record)")

    # ------------------------------------------------------------------ 6
    step("Final record, RAG log, vector store deleted")
    p = prov(run_id)
    ok(p["status"] == "complete" and p["mode"] == "live", "status complete, mode live")
    ok(p["setup"]["scenario_files"][0]["filename"] == "repairrank_scenario.pdf", "scenario file recorded")
    ok(p["setup"]["framework_agents"]["model"] == builder.FRAMEWORK_MODEL,
       f"framework model recorded as {p['setup']['framework_agents']['model']}")
    rg = p["rag"]
    t = rg["totals"]
    print(f"   ..    RAG totals: {t}; calls by agent: {rg['search_calls_by_agent']}")
    for srch in rg["searches"]:
        qs = "; ".join(f"{q['query'][:70]} [{q['source']}, {len(q.get('hits') or [])} hits]"
                       for q in srch["queries"])
        print(f"   ..      {srch['agent']}: {srch['outcome']} — {qs}")
    over = [a for a, n in rg["search_calls_by_agent"].items()
            if n > rg["budgets_per_agent"].get(next((s["kind"] for s in rg["searches"] if s["agent"] == a), ""), 99)]
    ok(not over, "no agent exceeded its search budget")
    ok(rg["cleanup"] and rg["cleanup"].get("vector_store_deleted"), f"cleanup: {rg['cleanup']}")
    from openai import OpenAI, NotFoundError
    try:
        OpenAI().vector_stores.retrieve(vs_id)
        ok(False, f"vector store {vs_id} still exists")
    except NotFoundError:
        ok(True, f"vector store {vs_id} is gone on OpenAI")
    gs = p["gate_statistics"]
    ok(gs["manuscript_acceptance"]["send_backs"] == 1, "1 send-back recorded")
    ok(gs["reviewer_added_flags"]["count"] == 1, "reviewer-added flag counted")
    pdf = render_provenance_pdf(p)
    pdf_path = os.path.join(run.output_dir, "report.pdf")
    with open(pdf_path, "wb") as f:
        f.write(pdf)
    ok(len(pdf) > 10000, "PDF rendered")
    tok = {k: sum(a[k] for a in p["models"]["per_agent"]) for k in ("input_tokens", "output_tokens", "reasoning_tokens")}

    print(f"\nLIVE RUN PASSED ({STEP[0]} steps) with {len(WARNINGS)} warning(s)")
    for w in WARNINGS:
        print(f"  WARN: {w}")
    print(f"Model calls: {p['models']['total_calls']} · tokens {tok}")
    print(f"Run folder : {run.output_dir}")
    print(f"PDF        : {pdf_path}")


if __name__ == "__main__":
    main()
