"""RAG module + scenario files: no API calls (local backend, demo runs).

    python -m web_framework_expanded.tests.test_rag          # from repo root

Checks the search tool's limits (budget, cache, repeat refusal, caps, doc
filter), the builder swap (RAG on → search_documents; off → lexical search),
the provenance block, cleanup, PDF/DOCX extraction, and the Setup route with
a scenario uploaded as a file.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import tempfile
import time

os.environ.pop("OPENAI_API_KEY", None)  # guarantees the local backend

import web_framework_expanded.agents_runtime.mock_runner as mock_runner  # noqa: E402
import web_framework_expanded.agents_runtime.runner as runner  # noqa: E402
import web_framework_expanded.provenance as provmod  # noqa: E402
from web_framework_expanded import rag  # noqa: E402
from web_framework_expanded.agents_runtime import builder  # noqa: E402
from web_framework_expanded.agents_runtime import mock_fixtures as fx  # noqa: E402
from web_framework_expanded.app import app  # noqa: E402
from web_framework_expanded.config import RAG_BUDGETS, RAG_REPLY_CHARS  # noqa: E402
from web_framework_expanded.rag.search_tool import run_search  # noqa: E402
from web_framework_expanded.report_pdf import render_provenance_pdf  # noqa: E402
from web_framework_expanded.run_registry import registry  # noqa: E402
from web_framework_expanded.text_extract import ExtractError, extract_text  # noqa: E402
from web_framework_expanded.tools.scenario_tools import current_run_id  # noqa: E402

TMP_OUT = tempfile.mkdtemp(prefix="auditloop_rag_")
provmod.OUTPUTS_DIR = TMP_OUT
runner.OUTPUTS_DIR = TMP_OUT
mock_runner.STEP_DELAY = 0.02
STEP = [0]


def step(title: str) -> None:
    STEP[0] += 1
    print(f"\n[{STEP[0]:02d}] {title}")


def ok(cond, msg: str) -> None:
    if not cond:
        print(f"   FAIL  {msg}")
        sys.exit(1)
    print(f"   ok    {msg}")


DOCS = [
    {"id": "ctx_001", "category": "policy_or_framework", "title": "Tenant handbook", "filename": "handbook.md",
     "content": ("Repair requests are triaged within 48 hours. "
                 "A tenant whose request is denied may appeal within 14 days to the housing ombudsman. ") * 6},
    {"id": "ctx_002", "category": "technical_artifact", "title": "Model card", "filename": "card.md",
     "content": ("The RepairRank model scores free-text requests. Training data came from 2019-2022 tickets. "
                 "Gas leak reports written informally were under-scored in validation. ") * 6},
    {"id": "ctx_003", "category": "stakeholder_context", "title": "Union notes", "filename": "",
     "content": "Tenants report that elderly residents rarely use the online form and phone in instead. " * 6},
]


def make_run(rag_on: bool, mock: bool = True):
    docs = [dict(d, chars=len(d["content"])) for d in DOCS]
    return registry.create(scenario="RepairRank scenario.", agents_config=[], context_documents=docs,
                           lead_reviewer="T", mock=mock, rag=rag_on)


def tool_names(agent_tool_or_agent) -> list[str]:
    return [t.name for t in agent_tool_or_agent.tools]


def main() -> None:
    # ------------------------------------------------------------------ 1
    step("Indexing (demo run → local backend, nothing uploaded)")
    run = make_run(True)
    rag.prepare_run(run)
    ok(rag.active_run(run), "RAG active for the run")
    ok(run.rag_state["backend"] == "local_lexical", "backend = local_lexical")
    ok(run.rag_state["fallback_reason"] == "demo run", "reason recorded: demo run")
    ok(run.rag_state["index"]["chunks"] >= 3, f"{run.rag_state['index']['chunks']} chunks indexed")
    retr = rag._RETRIEVERS[run.id]

    # ------------------------------------------------------------------ 2
    step("Builder swap: RAG on → search_documents + rules; off → lexical search")
    current_run_id.set(run.id)
    orch = builder.build_orchestrator([], [])
    names = tool_names(orch)
    ok("search_documents" in names and "search_context_documents" not in names,
       "Orchestrator: search_documents replaces search_context_documents")
    ok("## Document search" in orch.instructions and "5 search call(s)" in orch.instructions,
       "Orchestrator instructions carry the search rules with its budget (5)")
    paths_agent = builder.build_path_generation_agent()
    ok("3 search call(s)" in paths_agent.instructions, "Path agent rules show its budget (3)")
    run_off = make_run(False)
    current_run_id.set(run_off.id)
    rag.prepare_run(run_off)
    orch_off = builder.build_orchestrator([], [])
    ok("search_context_documents" in tool_names(orch_off) and "search_documents" not in tool_names(orch_off),
       "RAG off: lexical search kept, no search_documents")
    ok("Document search" not in orch_off.instructions, "RAG off: no search rules in the prompt")
    ok(rag.provenance_section(run_off) is None, "RAG off: no rag block in provenance")
    current_run_id.set(run.id)

    # ------------------------------------------------------------------ 3
    step("Search: hits cite ctx ids; budget counts backend calls only")
    out = run_search(run, retr, "domain_expert", "Expert A",
                     ["appeal deadline for denied repair requests", "gas leak under-scored informal reports"], None)
    ok("ctx_001" in out and "ctx_002" in out, "both queries answered from the right documents")
    ok(f"searches left: {RAG_BUDGETS['domain_expert'] - 1}" in out, "one call used, budget shown")
    ok(run.rag_state["used"]["Expert A"] == 1, "Expert A: 1 call counted for 2 queries")

    step("Repeats: own repeat refused; another agent's reworded query served from cache")
    out = run_search(run, retr, "domain_expert", "Expert A", ["appeal deadline for denied repair requests"], None)
    ok(out.startswith("Already searched"), "own exact repeat refused")
    ok(run.rag_state["used"]["Expert A"] == 1, "refusal did not use budget")
    out = run_search(run, retr, "domain_expert", "Expert B", ["What is the deadline to appeal denied repair requests?"], None)
    ok("cached: same as" in out and "ctx_001" in out, "Expert B reworded query → cache hit with passages")
    ok(run.rag_state["used"].get("Expert B", 0) == 0, "cache hit did not use Expert B's budget")
    out = run_search(run, retr, "domain_expert", "Expert B",
                     ["appeal deadline for denied repair requests", "how do elderly residents submit requests"], None)
    ok(run.rag_state["used"]["Expert B"] == 1, "mixed call (1 cached + 1 new) used one call")
    ok("ctx_003" in out, "new query found the union notes")

    step("Caps: max 3 queries per call, document filter, reply size")
    out = run_search(run, retr, "orchestrator", "Orchestrator",
                     ["training data years", "triage time", "ombudsman", "fourth query"], ["ctx_002", "ctx_999"])
    ok("only the first 3 queries were run" in out, "4th query dropped with a note")
    ok("unknown document ids ignored: ['ctx_999']" in out, "unknown doc id reported")
    hit_ids = {h["doc_id"] for q in run.rag_state["searches"][-1]["queries"] for h in q["hits"]}
    ok(hit_ids <= {"ctx_002"}, f"document filter respected (hits from {sorted(hit_ids) or 'none'})")
    ok(len(out) <= RAG_REPLY_CHARS + 30, f"reply {len(out)} chars ≤ cap")

    step("Budget runs out (Path agent: 3 calls)")
    for i, q in enumerate(["triage hours", "ombudsman appeal", "phone requests elderly"]):
        run_search(run, retr, "path_generation", "Path Generation Agent", [q], None)
    out = run_search(run, retr, "path_generation", "Path Generation Agent", ["model training tickets"], None)
    ok(out.startswith("Search budget used"), "4th call refused")

    # ------------------------------------------------------------------ 4
    step("The SDK tool itself accepts the schema (list + optional ids)")
    from agents.tool_context import ToolContext
    tool = rag.search_tool_for(run, "recommendations", "Recommendations Agent")
    ok("3 time(s)" in tool.description, "tool description states the budget")
    args = json.dumps({"queries": ["gas leak informal"], "document_ids": None})
    ctx = ToolContext(context=None, tool_name=tool.name, tool_call_id="t1", tool_arguments=args)
    res = asyncio.run(tool.on_invoke_tool(ctx, args))
    ok("ctx_002" in str(res), "invoked through the Agents SDK tool wrapper")

    # ------------------------------------------------------------------ 5
    step("Provenance block and cleanup")
    sec = rag.provenance_section(run)
    json.dumps(sec)  # must be serialisable
    t = sec["totals"]
    ok(t["served_from_cache"] >= 2 and t["refused_repeat"] == 1 and t["refused_budget"] == 1,
       f"totals: {t}")
    ok(rag.summary_line(sec).startswith("on (local index)"), f"summary: {rag.summary_line(sec)}")
    rag.cleanup_run(run)
    ok(not rag.active_run(run) and run.rag_state["cleanup"], "cleanup recorded; RAG inactive")
    ok(rag.search_tool_for(run, "domain_expert", "X") is None, "no tool after cleanup")
    rag.cleanup_run(run)  # second call is a no-op
    ok(True, "cleanup is safe to call twice")

    # ------------------------------------------------------------------ 6
    step("Text extraction: PDF, DOCX, unsupported type")
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    cv = canvas.Canvas(buf)
    cv.drawString(72, 720, "Scenario: RepairRank delayed a gas leak report for eleven days.")
    cv.save()
    pdf_bytes = buf.getvalue()
    ok("gas leak report" in extract_text("s.pdf", pdf_bytes), "PDF text extracted")
    import docx
    d = docx.Document()
    d.add_paragraph("Tenant union notes: elderly residents phone in their requests.")
    dbuf = io.BytesIO()
    d.save(dbuf)
    docx_bytes = dbuf.getvalue()
    ok("elderly residents" in extract_text("n.docx", docx_bytes), "DOCX text extracted")
    try:
        extract_text("x.exe", b"MZ")
        ok(False, "unsupported type must fail")
    except ExtractError as e:
        ok("unsupported file type" in str(e), "unsupported type → clear error")

    # ------------------------------------------------------------------ 7
    step("Setup route: scenario as a file, context DOCX, RAG on (mock)")
    c = app.test_client()
    llm_only = [a for a in fx.PANEL if a["type"] == "llm"]

    def form(**extra):
        data = {"scenario": "", "lead_reviewer": "T", "mock_mode": "1", "rag_mode": "1",
                "domain_model": "gpt-5", "domain_reasoning": "medium",
                "expert_type": [a["type"] for a in llm_only],
                "expert_name": [a["name"] for a in llm_only],
                "expert_tool_description": [a["tool_description"] for a in llm_only],
                "expert_responsibilities": [a.get("responsibilities", "") for a in llm_only],
                "expert_role": ["" for _ in llm_only],
                "expert_model": [a["model"] for a in llm_only],
                "expert_reasoning": [a["reasoning_effort"] or "" for a in llm_only]}
        data.update(extra)
        return data

    r = c.post("/run", data=form(), content_type="multipart/form-data")
    ok(r.status_code == 400 and b"scenario" in r.data, "no text and no file → 400")
    r = c.post("/run", data=form(scenario_file=(io.BytesIO(b"MZ"), "bad.exe")),
               content_type="multipart/form-data")
    ok(r.status_code == 400 and b"bad.exe" in r.data, "unsupported scenario file → 400 naming it")
    r = c.post("/run", data=form(
        scenario_file=(io.BytesIO(pdf_bytes), "scenario.pdf"),
        context_stakeholder_context=(io.BytesIO(docx_bytes), "union.docx"),
    ), content_type="multipart/form-data")
    ok(r.status_code == 302, "file-only scenario accepted")
    run_id = r.headers["Location"].rstrip("/").split("/")[-1]
    run2 = registry.get(run_id)
    ok("=== Scenario file: scenario.pdf ===" in run2.scenario and "gas leak report" in run2.scenario,
       "scenario text taken from the PDF")
    end = time.time() + 15
    while time.time() < end and run2.state != "done":
        time.sleep(0.05)
    ok(run2.state == "done", "mock Phase 1 finished")
    p = json.load(open(run2.provenance_path))
    sf = p["setup"]["scenario_files"]
    ok(len(sf) == 1 and sf[0]["filename"] == "scenario.pdf" and len(sf[0]["sha256"]) == 64
       and "_bytes" not in sf[0], "setup.scenario_files has name + sha256, no raw bytes")
    ok(os.path.isfile(sf[0]["stored_path"]), "original scenario PDF saved under uploads/")
    cd = p["setup"]["context_documents"][0]
    ok(cd["filename"] == "union.docx" and cd.get("file_sha256") and os.path.isfile(cd["stored_path"]),
       "context DOCX saved with its file hash")
    ok(p["rag"]["backend"] == "local_lexical" and p["rag"]["fallback_reason"] == "demo run",
       "provenance rag block: local index (demo run)")
    summ = c.get(f"/run/{run_id}/provenance_summary").get_json()["summary"]
    ok((summ.get("document_search") or "").startswith("on (local index)"), "summary shows document search")
    ok(len(render_provenance_pdf(p)) > 1000, "PDF renders with the RAG row")
    rag.cleanup_run(run2)

    print(f"\nALL {STEP[0]} STEPS PASSED\nRun folder: {run2.output_dir}")


if __name__ == "__main__":
    main()
