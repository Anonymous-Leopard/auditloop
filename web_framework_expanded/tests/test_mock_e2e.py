"""End-to-end demo run: every reviewer-facing feature, no API calls.

Drives the real Flask routes and the real worker threads; only the agents'
answers are prewritten (agents_runtime/mock_runner.py). Costs nothing.

    python -m web_framework_expanded.tests.test_mock_e2e          # from repo root

Outputs go to a temporary folder (path printed at the end), not to
web_framework_expanded/outputs/.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time

os.environ.setdefault("OPENAI_API_KEY", "sk-mock-not-used")

import web_framework_expanded.agents_runtime.mock_runner as mock_runner  # noqa: E402
import web_framework_expanded.agents_runtime.phase34_runner as phase34  # noqa: E402
import web_framework_expanded.agents_runtime.runner as runner  # noqa: E402
import web_framework_expanded.provenance as provmod  # noqa: E402
from web_framework_expanded.agents_runtime import mock_fixtures as fx  # noqa: E402
from web_framework_expanded.app import app  # noqa: E402
from web_framework_expanded.report_pdf import render_provenance_pdf  # noqa: E402
from web_framework_expanded.run_registry import registry  # noqa: E402
from web_framework_expanded.schemas.paths import PathGenerationResult  # noqa: E402
from web_framework_expanded.schemas.recommendations import RecommendationResult  # noqa: E402

TMP_OUT = tempfile.mkdtemp(prefix="auditloop_mock_")
provmod.OUTPUTS_DIR = TMP_OUT
runner.OUTPUTS_DIR = TMP_OUT
mock_runner.STEP_DELAY = 0.02

REVIEWER = "Test Reviewer"
c = app.test_client()
STEP = [0]


def step(title: str) -> None:
    STEP[0] += 1
    print(f"\n[{STEP[0]:02d}] {title}")


def ok(cond, msg: str) -> None:
    if not cond:
        print(f"   FAIL  {msg}")
        sys.exit(1)
    print(f"   ok    {msg}")


def wait_for(run_id: str, pred, what: str, timeout: float = 15.0):
    end = time.time() + timeout
    while time.time() < end:
        snap = c.get(f"/run/{run_id}/status").get_json()
        if pred(snap):
            return snap
        time.sleep(0.05)
    print(f"   FAIL  timed out waiting for: {what}")
    print("   last logs:", "\n".join(snap.get("logs", [])[-15:]))
    sys.exit(1)


def prov(run_id: str) -> dict:
    r = c.get(f"/run/{run_id}/provenance.json")
    return json.loads(r.data)


def form(agents: list[dict], **extra) -> dict:
    data = {
        "scenario": fx.SCENARIO, "lead_reviewer": REVIEWER, "mock_mode": "1",
        "domain_model": "gpt-5", "domain_reasoning": "medium",
        "expert_type": [], "expert_name": [], "expert_tool_description": [],
        "expert_responsibilities": [], "expert_role": [], "expert_model": [], "expert_reasoning": [],
    }
    for a in agents:
        data["expert_type"].append(a["type"])
        data["expert_name"].append(a["name"])
        data["expert_tool_description"].append(a["tool_description"])
        data["expert_responsibilities"].append(a.get("responsibilities", ""))
        data["expert_role"].append(a.get("role", ""))
        data["expert_model"].append(a["model"])
        data["expert_reasoning"].append(a["reasoning_effort"] or "")
    data.update(extra)
    return data


def main() -> None:
    # ------------------------------------------------------------------ 1
    step("Fixtures validate against the real schemas")
    PathGenerationResult.model_validate({"final_paths": fx.PATHS, "strategic_guidance": fx.STRATEGIC_GUIDANCE})
    RecommendationResult.model_validate(fx.recommendations(fx.PATHS))
    ok(True, "paths and manuscript fixtures are schema-valid")

    step("Live runs still use the real Agents SDK Runner")
    from agents import Runner as SDKRunner

    class _R:  # minimal run-like object
        mock = False
    ok(runner.runner_for(_R()) is SDKRunner, "runner.py → agents.Runner when mock=False")
    ok(phase34.runner_for(_R()) is phase34.Runner, "phase34_runner.py → its module Runner when mock=False")
    _R.mock = True
    ok(runner.runner_for(_R()) is mock_runner.MockRunner, "mock=True → MockRunner")

    # ------------------------------------------------------------------ 2
    step("Setup validation")
    r = c.post("/run", data=form(fx.PANEL, lead_reviewer=""))
    ok(r.status_code == 400, "missing lead reviewer → 400")
    bad = [dict(fx.PANEL[1], reasoning_effort="minimal")]  # o3 does not accept minimal
    r = c.post("/run", data=form(bad))
    ok(r.status_code == 400 and b"does not accept" in r.data, "invalid model/reasoning pair (o3+minimal) → 400")
    ok(c.get("/presets/mock-demo").status_code == 404, "preset panels removed")

    r = c.post("/run", data=form(fx.PANEL))
    ok(r.status_code == 302, "valid demo run launched")
    run_id = r.headers["Location"].rstrip("/").split("/")[-1]
    run = registry.get(run_id)
    ok(run.mock is True, f"run {run_id} created with mock=True")
    page = c.get(f"/run/{run_id}").data.decode()
    ok("Demo run" in page and "[MOCK" not in page, "run page shows the demo banner, no [MOCK] tags")
    ok("DEMO_EXAMPLES = [" in page and "Critical" in page, "demo examples sent to the severity gate")

    # ------------------------------------------------------------------ 3
    step("Experts, Orchestrator and the human expert pause")
    snap = wait_for(run_id, lambda s: s["state"] == "awaiting_human", "human expert question")
    ok(snap["pending_human_request"]["expert"] == "Tenant Union Representative", "run paused for the human expert")
    r = c.post(f"/run/{run_id}/human_answer", json={"answer": ""})
    ok(r.status_code == 400, "empty human answer → 400")
    r = c.post(f"/run/{run_id}/human_answer",
               json={"answer": "Low-priority tenants call the office repeatedly; non-English speakers usually give up."})
    ok(r.status_code == 200, "human answer delivered")
    snap = wait_for(run_id, lambda s: s["state"] == "done", "first stage done")
    ok("[MOCK" not in json.dumps(snap), "no [MOCK] tags in the flags, answers or log")
    flags = snap["final_output"]["ethical_flags"]
    ok(len(flags) == len(fx.FLAGS) + 1, f"{len(flags)} flags (6 agent + 1 from the human answer)")
    ok(run.output_dir.endswith("_MOCK"), "output folder ends in _MOCK")
    p = prov(run_id)
    ok(p["mode"] == "mock" and "mock_note" in p, "provenance mode=mock with mock_note")
    ok(any(d.get("gate") == "human_domain_expert" for d in p["decision_log"]), "human answer in decision log")

    # ------------------------------------------------------------------ 4
    step("Per-expert model pairs recorded")
    panel = {x["name"]: x for x in p["panel"]}
    ok(panel["Fairness and Accountability Expert"]["model"] == "o3"
       and panel["Fairness and Accountability Expert"]["reasoning_effort"] == "medium", "o3/medium")
    ok(panel["Safety and Technical Robustness Expert"]["reasoning_effort"] is None, "gpt-4.1 → no reasoning")
    ok(panel["Tenant Union Representative"]["relay_model"] == "gpt-5-mini", "human relay gpt-5-mini")
    ok("gpt-5.2" in p["setup"]["model_catalog"]["models"], "catalog recorded in setup")
    snaps = {m.get("agent"): m.get("returned_model_snapshots") for m in p["models"]["per_agent"]}
    ok(snaps.get("Orchestrator") == ["demo (no model called)"], "model calls labelled 'demo (no model called)'")
    ok(p["models"]["capture_method"].startswith("Demo run"), "capture method says no model was called")

    # ------------------------------------------------------------------ 5
    step("Severity gate: reasons required")
    short = {str(i + 1): {"severity": "High", "reason": "short"} for i in range(len(flags))}
    r = c.post(f"/run/{run_id}/severity", json={"reviewer": REVIEWER, "decisions": short})
    ok(r.status_code == 400, "reason under the minimum length → 400")
    r = c.post(f"/run/{run_id}/paths/start")
    ok(r.status_code in (400, 409), "path generation refused before every severity is set")
    sev = ["Critical", "High", "High", "Medium", "Critical", "High", "Medium"]
    good = {str(i + 1): {"severity": sev[i % len(sev)],
                         "reason": f"Flag {i + 1}: evidence shows real harm to tenants"} for i in range(len(flags))}
    r = c.post(f"/run/{run_id}/severity", json={"reviewer": REVIEWER, "decisions": good})
    ok(r.status_code == 200, "all severities saved with reasons")
    good["1"] = {"severity": "High", "reason": "Revised after rereading: retention is limited in practice"}
    r = c.post(f"/run/{run_id}/severity", json={"reviewer": "Second Reviewer", "decisions": good})
    ok(r.status_code == 200, "severity revised by a second reviewer")

    # ------------------------------------------------------------------ 6
    step("Add a flag the agents did not raise")
    r = c.post(f"/run/{run_id}/flags/add", json={
        "reviewer": REVIEWER, "flag_description": "Model is retrained on data from tenants who opted out of research",
        "evidence": "Reviewer knowledge of the retraining pipeline", "hleg_requirement": 3,
        "severity": "High", "reason": "short"})
    ok(r.status_code == 400, "reviewer flag with a short reason → 400")
    r = c.post(f"/run/{run_id}/flags/add", json={
        "reviewer": REVIEWER, "flag_description": "Model is retrained on data from tenants who opted out of research",
        "evidence": "Reviewer knowledge of the retraining pipeline", "hleg_requirement": 3,
        "hleg_note": "consent", "severity": "High", "reason": "Opt-out tenants are still in the training set"})
    ok(r.status_code == 200, "reviewer flag added")

    # ------------------------------------------------------------------ 7
    step("Path gate: initial, refine (delete + comment), proceed")
    r = c.post(f"/run/{run_id}/paths/start")
    ok(r.status_code == 200, "path generation started")
    r = c.post(f"/run/{run_id}/flags/add", json={
        "reviewer": REVIEWER, "flag_description": "Too late", "evidence": "x", "hleg_requirement": 1,
        "severity": "Low", "reason": "This should be refused now"})
    ok(r.status_code in (400, 409), "adding a flag after paths start is refused")
    r = c.post(f"/run/{run_id}/severity", json={"reviewer": REVIEWER, "decisions": good})
    ok(r.status_code in (400, 409), "changing severities after paths start is refused")
    snap = wait_for(run_id, lambda s: s["path_phase_state"] == "awaiting_feedback", "initial paths")
    paths = snap["paths_output"]["final_paths"]
    ok(any(pp["name"] == "Address reviewer-raised concerns" for pp in paths),
       f"{len(paths)} paths; reviewer-added flag covered by a path")
    r = c.post(f"/run/{run_id}/paths/refine", json={"deleted_ids": [2]})
    ok(r.status_code == 400, "refine without reviewer → 400")
    r = c.post(f"/run/{run_id}/paths/refine", json={
        "reviewer": REVIEWER, "deleted_ids": [4], "comments": {"1": "Name the fire service as co-owner"},
        "free_text": "Keep costs realistic for a city budget"})
    ok(r.status_code == 200, "refine sent (delete #4, comment on #1)")
    snap = wait_for(run_id, lambda s: s["path_phase_state"] == "awaiting_feedback"
                    and len(registry.get(run_id).paths_versions) == 2, "revised paths")
    paths = snap["paths_output"]["final_paths"]
    ok(4 not in [pp["id"] for pp in paths], "path #4 removed")
    ok("fire service as co-owner" in paths[0]["description"], "comment applied to path #1")
    kept = [pp for pp in paths if pp["id"] != 3]  # drop #3 at proceed via the × control
    r = c.post(f"/run/{run_id}/paths/proceed", json={"reviewer": REVIEWER, "kept_paths": kept})
    ok(r.status_code == 200, "proceed with a curated set (path #3 dropped)")

    # ------------------------------------------------------------------ 8
    step("Manuscript gate: send back, stale version, accept")
    snap = wait_for(run_id, lambda s: s["recommendations_phase_state"] == "awaiting_acceptance", "manuscript v1")
    ok(snap["recommendations_version"] == 1, "manuscript v1 awaiting acceptance")
    ok(os.path.exists(os.path.join(run.output_dir, "paths.json")), "paths.json saved")
    pdf = c.get(f"/run/{run_id}/report.pdf")
    ok(pdf.status_code == 200 and pdf.data[:4] == b"%PDF", "PDF downloadable before acceptance (DRAFT)")
    r = c.post(f"/run/{run_id}/recommendations/send_back",
               json={"reviewer": REVIEWER, "instructions": "too short", "version": 1})
    ok(r.status_code == 400, "send back with short instructions → 400")
    r = c.post(f"/run/{run_id}/recommendations/send_back", json={
        "reviewer": REVIEWER, "version": 1,
        "instructions": "Add a named owner and a deadline to every recommendation."})
    ok(r.status_code == 200, "sent back")
    snap = wait_for(run_id, lambda s: s["recommendations_phase_state"] == "awaiting_acceptance"
                    and s["recommendations_version"] == 2, "manuscript v2")
    ok("named owner" in snap["recommendations_output"]["executive_summary"], "v2 quotes the instructions")
    r = c.post(f"/run/{run_id}/recommendations/accept", json={"reviewer": REVIEWER, "version": 1})
    ok(r.status_code == 409, "accepting a stale version (v1) → 409")
    r = c.post(f"/run/{run_id}/recommendations/accept", json={"reviewer": "Second Reviewer", "version": 2})
    ok(r.status_code == 200, "v2 accepted")
    wait_for(run_id, lambda s: s["recommendations_phase_state"] == "done", "run complete")
    r = c.post(f"/run/{run_id}/recommendations/accept", json={"reviewer": REVIEWER, "version": 2})
    ok(r.status_code == 409, "second accept → 409")

    # ------------------------------------------------------------------ 9
    step("Final provenance record")
    time.sleep(0.2)
    p = prov(run_id)
    gs = p["gate_statistics"]
    ok(p["status"] == "complete", "status complete only after acceptance")
    ok(gs["reviewer_added_flags"]["count"] == 1, "1 reviewer-added flag")
    ok(gs["manuscript_acceptance"]["send_backs"] == 1
       and gs["manuscript_acceptance"]["accepted_by"] == "Second Reviewer", "1 send-back; accepted by Second Reviewer")
    ok(len(p["outputs"]["recommendation_versions"]) == 2, "both manuscript versions kept")
    ok(len(p["outputs"]["path_versions"]) == 3, "3 path versions (initial, regeneration, final)")
    sev_dec = [d for d in p["decision_log"] if d.get("gate") == "severity"]
    ok(all(d.get("reason") for d in sev_dec), f"{len(sev_dec)} severity decisions, all with reasons")
    ok(any(d.get("action") == "revise" for d in sev_dec), "severity revision logged")
    timing = gs["gate_timing"]
    ok(all(timing[g]["decisions"] >= 1 for g in ("severity", "paths", "manuscript", "human_domain_expert")),
       "gate timing for all four gates")
    ok(all("seconds_to_decide" in d for d in p["decision_log"] if d.get("shown_at")), "every timed decision has seconds_to_decide")
    s = c.get(f"/run/{run_id}/provenance_summary").get_json()["summary"]
    ok(s["mode"] == "mock", "summary shows mode=mock")
    pdf = render_provenance_pdf(p)
    out_pdf = os.path.join(TMP_OUT, "mock_report.pdf")
    with open(out_pdf, "wb") as f:
        f.write(pdf)
    ok(len(pdf) > 10000, "final PDF rendered")

    print(f"\nALL {STEP[0]} STEPS PASSED")
    print(f"Run folder : {run.output_dir}")
    print(f"PDF        : {out_pdf}")


if __name__ == "__main__":
    main()
