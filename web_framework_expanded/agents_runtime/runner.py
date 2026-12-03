"""Background worker for the first stage of a run: the experts and the Orchestrator."""

from __future__ import annotations

import asyncio
import json
import os
import traceback
from datetime import datetime

from agents import Runner

from web_framework_expanded.api_keys import run_config_for
from web_framework_expanded.agents_runtime.builder import (
    build_domain_expert,
    build_human_expert,
    build_orchestrator,
)
from web_framework_expanded.agents_runtime.hooks import LoggingHooks
from web_framework_expanded.agents_runtime.model_capture import install_model_recorder
from web_framework_expanded.config import (
    FRAMEWORK_MODEL,
    FRAMEWORK_REASONING,
    MAX_ORCHESTRATOR_TURNS,
    REASONING_CAPABLE_MODELS,
    resolve_model_pair,
)
from web_framework_expanded.provenance import OUTPUTS_DIR, write_provenance
from web_framework_expanded.run_registry import registry
from web_framework_expanded.tools.scenario_tools import current_run_id
from web_framework_expanded import rag  # RAG hook (optional package)


install_model_recorder()


def runner_for(run):
    """The real Agents SDK Runner, or the scripted MockRunner for demo runs."""
    if run is not None and getattr(run, "mock", False):
        from web_framework_expanded.agents_runtime.mock_runner import MockRunner
        return MockRunner
    return Runner


def _safe_name(name: str) -> str:
    base = os.path.basename(name or "file")
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in base) or "file"


def save_uploads(run, out_dir: str) -> None:
    """Write the original uploaded files to <run>/uploads/ and drop the bytes
    from memory. Each entry gets `stored_path` (used by the RAG index)."""
    items = [(f"scenario_{i + 1}", f) for i, f in enumerate(run.scenario_files)]
    items += [(d["id"], d) for d in run.context_documents]
    for prefix, item in items:
        raw = item.pop("_bytes", None)
        if raw is None:
            continue
        up_dir = os.path.join(out_dir, "uploads")
        os.makedirs(up_dir, exist_ok=True)
        path = os.path.join(up_dir, f"{prefix}_{_safe_name(item.get('filename'))}")
        with open(path, "wb") as fh:
            fh.write(raw)
        item["stored_path"] = path


def register_framework_agent(run_id: str, name: str, role: str) -> None:
    registry.register_agent_settings(
        run_id, name, role, FRAMEWORK_MODEL, FRAMEWORK_REASONING,
        reasoning_applied=FRAMEWORK_MODEL in REASONING_CAPABLE_MODELS,
    )


def expert_model_pair(cfg: dict, default_model: str, default_reasoning: str):
    """The (model, reasoning level or None) an expert runs with.

    Each expert row carries its own `model` and `reasoning_effort`; a row
    without them uses the run's default pair.
    """
    model = cfg.get("model") or default_model
    effort = cfg.get("reasoning_effort") if "model" in cfg else default_reasoning
    model, effort, err = resolve_model_pair(model, effort)
    if err:
        raise ValueError(f"Expert '{cfg.get('name')}': {err}")
    return model, effort


def _build_experts(agents_config: list[dict], default_model: str, default_reasoning: str,
                   run_config=None):
    """Turn the Setup page's expert rows into (tools, metadata) for the Orchestrator.

    Duplicate names get a suffix (`_2`, `_3`, ...). Each expert gets its own
    model and reasoning level, and runs with `run_config` (the run's own
    OpenAI key; see api_keys.run_config_for).
    """
    expert_tools = []
    experts_meta = []
    seen: dict[str, int] = {}

    for cfg in agents_config:
        raw_name = (cfg.get("name") or "Expert").strip() or "Expert"
        if raw_name in seen:
            seen[raw_name] += 1
            name = f"{raw_name}_{seen[raw_name]}"
        else:
            seen[raw_name] = 1
            name = raw_name

        tool_description = (cfg.get("tool_description") or "").strip()
        model, reasoning = expert_model_pair(cfg, default_model, default_reasoning)

        if cfg["type"] == "llm":
            responsibilities = (cfg.get("responsibilities") or "").strip()
            tool, tool_name = build_domain_expert(
                name, responsibilities, tool_description, model=model, reasoning=reasoning,
                run_config=run_config,
            )
            experts_meta.append({
                "name": name,
                "type": "llm",
                "tool_name": tool_name,
                "tool_description": tool_description or responsibilities[:300],
                "model": model,
                "reasoning_effort": reasoning,
            })
        elif cfg["type"] == "human":
            role = (cfg.get("role") or "Human Expert").strip()
            tool, tool_name = build_human_expert(
                name, role, tool_description, model=model, reasoning=reasoning,
                run_config=run_config,
            )
            experts_meta.append({
                "name": name,
                "type": "human",
                "tool_name": tool_name,
                "tool_description": tool_description or f"Human expert: {role}",
                "model": model,
                "reasoning_effort": reasoning,
            })
        else:
            raise ValueError(f"Unknown expert type: {cfg.get('type')}")

        expert_tools.append(tool)

    return expert_tools, experts_meta


async def _run_async(run_id: str) -> None:
    run = registry.get(run_id)
    if run is None:
        return

    registry.set_state(run_id, "running")

    # Create the run folder up front so provenance can be written even if
    # the first stage fails part-way.
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = "_MOCK" if run.mock else ""
    out_dir = os.path.join(OUTPUTS_DIR, f"{timestamp}_{run_id}{suffix}")
    os.makedirs(out_dir, exist_ok=True)
    run.output_dir = out_dir
    save_uploads(run, out_dir)
    registry.mark_phase_time(run_id, "phase1_started_at")
    write_provenance(run)
    await asyncio.to_thread(rag.prepare_run, run)  # RAG hook

    registry.append_log(
        run_id,
        f"Run {run_id} starting — {len(run.agents_config)} expert(s); "
        f"default domain model={run.domain_model}, reasoning={run.domain_reasoning}.",
    )

    # One RunConfig for the whole phase: the Orchestrator's run and every
    # expert's nested run use the run's own OpenAI key.
    run_config = run_config_for(run)
    expert_tools, experts_meta = _build_experts(
        run.agents_config, run.domain_model, run.domain_reasoning, run_config=run_config
    )
    registry.append_log(
        run_id,
        "Built experts: "
        + ", ".join(
            f"{m['name']} ({m['model']}/{m['reasoning_effort'] or 'no reasoning'})"
            for m in experts_meta
        ),
    )
    for m in experts_meta:
        run.expert_tool_names[m["tool_name"]] = m["name"]
        registry.register_agent_settings(
            run_id,
            m["name"],
            "domain_expert" if m["type"] == "llm" else "human_expert_relay",
            m["model"],
            m["reasoning_effort"],
            reasoning_applied=m["model"] in REASONING_CAPABLE_MODELS
            and m["reasoning_effort"] is not None,
        )

    orchestrator = build_orchestrator(experts_meta, expert_tools)
    register_framework_agent(run_id, orchestrator.name, "orchestrator")

    result = await runner_for(run).run(
        starting_agent=orchestrator,
        input="Begin the ethical audit. Follow your workflow.",
        max_turns=MAX_ORCHESTRATOR_TURNS,
        run_config=run_config,
        hooks=LoggingHooks(run_id),
    )

    final = result.final_output
    if final is None:
        registry.mark_error(run_id, "Orchestrator returned no final_output.")
        return

    output_path = os.path.join(out_dir, "output.json")
    payload = final.model_dump() if hasattr(final, "model_dump") else dict(final)
    with open(output_path, "w") as f:
        json.dump(payload, f, indent=2)

    registry.append_log(run_id, f"Saved output to {output_path}")
    for f in registry.expert_failures(run_id):
        registry.append_log(
            run_id,
            f"[WARNING] {f['expert']} failed ({f['attempts']} attempt(s)) and is MISSING from "
            f"this audit. Last error: {f['last_error'][:200]}",
        )
    registry.mark_phase_time(run_id, "phase1_completed_at")
    registry.mark_done(run_id, payload, output_path)
    prov_path = write_provenance(run)
    registry.append_log(run_id, f"[PROVENANCE] Written to {prov_path}")


def safe_write_provenance(run_id: str) -> None:
    """Write provenance without letting a failure mask the original error."""
    run = registry.get(run_id)
    if run is None:
        return
    try:
        write_provenance(run)
    except Exception as e:  # pragma: no cover - defensive
        registry.append_log(run_id, f"[PROVENANCE ERROR] {e!r}")


def run_audit(run_id: str) -> None:
    """Thread entry point. Sets the ContextVar then drives the async runner."""
    try:
        # Setting the ContextVar in the thread root frame propagates through
        # asyncio.run() and all spawned tasks inheriting this context.
        current_run_id.set(run_id)
        asyncio.run(_run_async(run_id))
    except Exception as e:
        registry.append_log(run_id, f"[ERROR] {e!r}")
        registry.append_log(run_id, traceback.format_exc())
        registry.mark_error(run_id, str(e))
        rag.cleanup_run(registry.get(run_id))  # RAG hook
        safe_write_provenance(run_id)
