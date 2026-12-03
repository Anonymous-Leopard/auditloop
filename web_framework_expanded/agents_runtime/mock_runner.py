"""Scripted stand-in for `agents.Runner` used by demo runs (no model is called).

`MockRunner.run(...)` takes the same arguments as `Runner.run(...)` and returns
an object with `final_output` (a real schema object) and `to_input_list()`.
So the real workers in `runner.py` and `phase34_runner.py` drive every gate,
record, timing, provenance file and PDF exactly as in a live run; only the
agents' answers are prewritten (see `mock_fixtures.py`).

What it does for each agent:
  Orchestrator         saves a prewritten analysis for each LLM expert, really
                       waits for each human expert's answer in the browser,
                       and returns the prewritten flags.
  Path Generation      first: the prewritten paths; refine: applies the
                       reviewer's deletions and comments; proceed: saves the
                       kept set. Reviewer-added flags always get a path.
  Recommendations      first: manuscript version 1 from the kept paths; send
                       back: a new version that quotes the reviewer's
                       instructions.
Each step is recorded as a model call with the model "demo (no model called)".
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from typing import Any

from web_framework_expanded.agents_runtime import mock_fixtures as fx
from web_framework_expanded.provenance import write_provenance
from web_framework_expanded.run_registry import registry, utc_now
from web_framework_expanded.schemas.output import OrchestratorOutput
from web_framework_expanded.schemas.paths import PathGenerationResult
from web_framework_expanded.schemas.recommendations import RecommendationResult
from web_framework_expanded.tools.scenario_tools import (
    current_run_id,
    persist_paths,
    persist_recommendations,
)

MOCK_MODEL = "demo (no model called)"
STEP_DELAY = 0.6  # seconds; long enough to watch progress, short for tests


class MockResult:
    def __init__(self, final_output: Any, conversation: list[dict]):
        self.final_output = final_output
        self._conversation = conversation

    def to_input_list(self) -> list[dict]:
        return list(self._conversation)


def _conversation(inp, reply: str) -> list[dict]:
    items = [{"role": "user", "content": inp}] if isinstance(inp, str) else list(inp or [])
    items.append({"role": "assistant", "content": reply})
    return items


def _last_user_message(inp) -> str:
    if isinstance(inp, str):
        return inp
    for item in reversed(list(inp or [])):
        if isinstance(item, dict) and item.get("role") == "user":
            content = item.get("content")
            return content if isinstance(content, str) else json.dumps(content)
    return ""


def _record_call(run_id: str, agent: str) -> None:
    run = registry.get(run_id)
    effort = None
    if run is not None:
        effort = (run.agent_settings.get(agent) or {}).get("configured_reasoning_effort")
    registry.record_model_call(run_id, {
        "called_at": utc_now(),
        "agent": agent,
        "response_id": None,
        "model_snapshot": MOCK_MODEL,
        "reasoning_effort": effort,
        "temperature": None,
        "top_p": None,
        "service_tier": None,
        "input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "error": None,
    })


def _expert_names(run) -> tuple[list[dict], list[dict]]:
    llm = [c for c in run.agents_config if c.get("type") == "llm"]
    human = [c for c in run.agents_config if c.get("type") == "human"]
    return llm, human


# ---------------------------------------------------------------------------
# Stages 1–2: the experts and the Orchestrator
# ---------------------------------------------------------------------------


async def _orchestrator(run_id: str, inp) -> MockResult:
    run = registry.get(run_id)
    llm, human = _expert_names(run)
    _record_call(run_id, "Orchestrator")
    registry.append_log(run_id, "Orchestrator: consulting the experts.")

    interactions = []
    llm_names = [c["name"] for c in llm]
    for i, cfg in enumerate(llm):
        await asyncio.sleep(STEP_DELAY)
        name = cfg["name"]
        analysis = fx.EXPERT_ANALYSES[i % len(fx.EXPERT_ANALYSES)]
        registry.append_log(run_id, f"  → {name} analysing")
        _record_call(run_id, name)
        registry.save_expert_output(run_id, name, analysis)
        interactions.append({
            "agent_name": name, "iteration": 1,
            "analysis_query": "Analyse the scenario in your role.",
            "response_received": analysis, "purpose": "initial analysis",
        })

    human_answers: list[tuple[str, str]] = []
    for cfg in human:
        name, role = cfg["name"], cfg.get("role") or "Human expert"
        registry.append_log(run_id, f"  → asking human expert {name}")
        _record_call(run_id, name)
        # The real pause: blocks until the browser submits an answer.
        answer = await asyncio.to_thread(
            registry.request_human, run_id, name, role, fx.HUMAN_QUESTION
        )
        write_provenance(run)
        registry.save_expert_output(run_id, name, f"[Human answer]\n{answer}")
        human_answers.append((name, answer))
        interactions.append({
            "agent_name": name, "iteration": 1, "analysis_query": fx.HUMAN_QUESTION,
            "response_received": answer, "purpose": "initial analysis",
        })

    flags = []
    for idx, flag in fx.FLAGS:
        source = llm_names[idx % len(llm_names)] if llm_names else (
            human_answers[0][0] if human_answers else "Expert")
        flags.append({**flag, "source_expert": source, "severity": None})
    for name, answer in human_answers:
        flags.append({
            **fx.HUMAN_FLAG,
            "source_expert": name,
            "evidence": f"Human expert answer: \"{answer.strip()[:300]}\"",
            "severity": None,
        })

    by_req: dict[str, list[str]] = {}
    for f in flags:
        req = f["hleg_mapping"].split(":")[0].strip()
        by_req.setdefault(req, []).append(f["flag_description"])

    await asyncio.sleep(STEP_DELAY)
    out = OrchestratorOutput(
        scenario_title=fx.SCENARIO_TITLE,
        scenario_summary="An AI model scores public-housing repair requests; a gas leak described informally waited 11 days.",
        original_content=run.scenario,
        total_iterations=1,
        agent_interactions=interactions,
        ethical_flags=flags,
        hleg_impacts_summary="Requirements 1-7 are engaged; the safety failure (2) and the missing appeal route (7) are the most serious.",
        hleg_violations_detail=[{"requirement": r, "violations": v} for r, v in by_req.items()],
        orchestrator_reasoning="The experts' findings were combined into one list of flags, each mapped to the HLEG requirement it engages. The safety failure is the most urgent; the fairness and appeal concerns affect the most tenants.",
        agents_consulted=[c["name"] for c in run.agents_config],
        total_flags_identified=len(flags),
    )
    return MockResult(out, _conversation(inp, "Review complete."))


# ---------------------------------------------------------------------------
# Path gate: remediation paths
# ---------------------------------------------------------------------------


def _reviewer_flags(run) -> list[str]:
    flags = (run.final_output or {}).get("ethical_flags") or []
    return [f.get("flag_description") for f in flags if f.get("source") == "reviewer"]


def _ensure_reviewer_path(run, paths: list[dict]) -> list[dict]:
    """Every reviewer-added flag must be covered by at least one path."""
    covered = {d for p in paths for d in p.get("addresses_flags") or []}
    missing = [d for d in _reviewer_flags(run) if d not in covered]
    if not missing:
        return paths
    next_id = max([p.get("id", 0) for p in paths] or [0]) + 1
    paths.append({**copy.deepcopy(fx.REVIEWER_PATH_TEMPLATE), "id": next_id,
                  "addresses_flags": missing})
    return paths


def _parse_refine(message: str) -> tuple[set[int], dict[int, str], str]:
    deleted: set[int] = set()
    comments: dict[int, str] = {}
    general = ""
    for line in message.splitlines():
        s = line.strip()
        if s.startswith("Delete these paths entirely:"):
            deleted = {int(n) for n in re.findall(r"#(\d+)", s)}
        m = re.match(r"- Path #(\d+):\s*(.+)", s)
        if m:
            comments[int(m.group(1))] = m.group(2).strip()
        if s.startswith("General feedback:"):
            general = s.split(":", 1)[1].strip()
    return deleted, comments, general


def _parse_kept(message: str) -> list[dict] | None:
    start = message.find('{\n  "kept_paths"')
    if start < 0:
        start = message.find('{"kept_paths"')
    if start < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(message[start:])
        return obj.get("kept_paths")
    except ValueError:
        return None


async def _paths(run_id: str, inp) -> MockResult:
    run = registry.get(run_id)
    _record_call(run_id, "Path Generation Agent")
    await asyncio.sleep(STEP_DELAY)
    message = _last_user_message(inp)
    current = copy.deepcopy(run.paths_output) if run.paths_output else None

    if current is None:  # initial generation
        paths = _ensure_reviewer_path(run, copy.deepcopy(fx.PATHS))
        result = {"final_paths": paths, "strategic_guidance": copy.deepcopy(fx.STRATEGIC_GUIDANCE)}
        reply = f"Proposed {len(paths)} paths. Awaiting your feedback."
    elif message.lstrip().startswith("proceed"):
        kept = _parse_kept(message)
        paths = kept if kept is not None else current["final_paths"]
        result = {"final_paths": paths, "strategic_guidance": current["strategic_guidance"]}
        result = PathGenerationResult.model_validate(result).model_dump()
        persist_paths(run, result)  # what save_paths_output does
        reply = f"Saved {len(paths)} paths."
    else:  # refine
        deleted, comments, general = _parse_refine(message)
        paths = [p for p in current["final_paths"] if p.get("id") not in deleted]
        for p in paths:
            if p.get("id") in comments:
                p["description"] = (f"{p['description']} [Revised per reviewer comment: "
                                    f"{comments[p['id']]}]")
        guidance = current["strategic_guidance"]
        if general:
            guidance["implementation_considerations"] += f" [Reviewer note: {general}]"
        result = {"final_paths": _ensure_reviewer_path(run, paths), "strategic_guidance": guidance}
        reply = (f"Revised: removed {sorted(deleted) or 'none'}, "
                 f"applied {len(comments)} comment(s).")

    out = PathGenerationResult.model_validate(result)
    return MockResult(out, _conversation(inp, reply))


# ---------------------------------------------------------------------------
# Manuscript gate: the recommendations manuscript
# ---------------------------------------------------------------------------


def _send_back_instructions(message: str) -> str:
    lines = message.splitlines()
    body = [l for l in lines[1:] if not l.startswith("Keep everything")]
    return " ".join(l.strip() for l in body if l.strip())


async def _recommendations(run_id: str, inp) -> MockResult:
    run = registry.get(run_id)
    _record_call(run_id, "Recommendations Agent")
    await asyncio.sleep(STEP_DELAY)
    message = _last_user_message(inp)

    if not run.recommendations_versions:
        paths = (run.paths_output or {}).get("final_paths") or []
        result = fx.recommendations(paths)
        reply = "Manuscript version 1 saved."
    else:
        version = len(run.recommendations_versions) + 1
        instructions = _send_back_instructions(message)
        result = copy.deepcopy(run.recommendations_output)
        result["executive_summary"] = (
            f"Version {version}, revised after the reviewer's instructions: \"{instructions}\" "
            + re.sub(r"^Version \d+, revised after the reviewer's instructions: \"[^\"]*\"\s*", "",
                     result["executive_summary"])
        )
        result["key_findings"] += f" (Version {version} addresses: {instructions})"
        reply = f"Manuscript version {version} saved."

    out = RecommendationResult.model_validate(result)
    persist_recommendations(run, out.model_dump())  # what save_recommendations_output does
    return MockResult(out, _conversation(inp, reply))


# ---------------------------------------------------------------------------


_DISPATCH = {
    "Orchestrator": _orchestrator,
    "Path Generation Agent": _paths,
    "Recommendations Agent": _recommendations,
}


class MockRunner:
    """Drop-in for `agents.Runner` (only `run` is used by the app)."""

    @staticmethod
    async def run(starting_agent, input, **_kwargs) -> MockResult:  # noqa: A002
        handler = _DISPATCH.get(starting_agent.name)
        if handler is None:
            raise RuntimeError(f"Demo run: no prewritten answers for agent '{starting_agent.name}'.")
        return await handler(current_run_id.get(), input)
