"""Background workers for the path gate (Path Generation) and the manuscript
gate (Recommendations).

Each worker pauses on a `threading.Event` until the reviewer acts. The
`/paths/refine`, `/paths/proceed`, `/recommendations/accept` and
`/recommendations/send_back` routes store the reviewer's decision on the run
and wake the worker. A refinement or send-back is appended to the agent's
conversation and `Runner.run` is called again, so the agent keeps its context.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import traceback

from agents import Runner

from web_framework_expanded.api_keys import run_config_for
from web_framework_expanded.agents_runtime.builder import (
    build_path_generation_agent,
    build_recommendations_agent,
)
from web_framework_expanded.agents_runtime.hooks import LoggingHooks
from web_framework_expanded.agents_runtime.runner import (
    register_framework_agent,
    safe_write_provenance,
)
from web_framework_expanded.config import MAX_PATH_TURNS, MAX_RECOMMENDATIONS_TURNS
from web_framework_expanded.provenance import run_output_dir, write_provenance
from web_framework_expanded.run_registry import registry, utc_now
from web_framework_expanded.tools.scenario_tools import current_run_id
from web_framework_expanded import rag  # RAG hook (optional package)


def runner_for(run):
    """This module's Runner (replaceable in tests), or MockRunner for demo runs."""
    if run is not None and getattr(run, "mock", False):
        from web_framework_expanded.agents_runtime.mock_runner import MockRunner
        return MockRunner
    return Runner


def _record_path_version(run, trigger: str) -> None:
    """Keep every path set the agent produced (initial + regenerations)."""
    if run.paths_output is None:
        return
    run.paths_versions.append({
        "version": len(run.paths_versions) + 1,
        "trigger": trigger,
        "generated_at": utc_now(),
        "paths": json.loads(json.dumps(run.paths_output, default=str)),
    })


def _ensure_json_file(run, filename: str, data, attr: str) -> None:
    """Write an output file the agent was supposed to save but didn't."""
    if data is None or getattr(run, attr):
        return
    out_dir = run_output_dir(run)
    if not out_dir or not os.path.isdir(out_dir):
        return
    path = os.path.join(out_dir, filename)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
    setattr(run, attr, path)
    registry.append_log(run.id, f"[SAVE] Agent did not save {filename}; wrote it from its final output.")


# ---------------------------------------------------------------------------
# Path gate: remediation paths
# ---------------------------------------------------------------------------


async def _run_paths_async(run_id: str) -> None:
    run = registry.get(run_id)
    if run is None:
        return

    registry.set_path_phase_state(run_id, "running")
    registry.append_log(run_id, "Phase 3 — Path Generation starting.")

    path_agent = build_path_generation_agent()
    register_framework_agent(run_id, path_agent.name, "path_generation")
    run_config = run_config_for(run)  # the run's own OpenAI key

    initial_input = (
        "Read the enriched audit output, the assessment scenario, and the "
        "system spec if available. Generate 3 to 5 remediation paths. Present "
        "them but do NOT call save_paths_output yet — wait for the human's "
        "feedback. The human will respond with either a refinement request or "
        "the word 'proceed' (optionally with a curated set)."
    )

    result = await runner_for(run).run(
        starting_agent=path_agent,
        input=initial_input,
        max_turns=MAX_PATH_TURNS,
        run_config=run_config,
        hooks=LoggingHooks(run_id),
    )

    # Persist conversation + parsed paths so the UI can render path cards.
    run.path_conversation = result.to_input_list()
    final = getattr(result, "final_output", None)
    if final is not None and hasattr(final, "model_dump"):
        run.paths_output = final.model_dump()
    elif isinstance(final, dict):
        run.paths_output = final
    _record_path_version(run, "initial")
    registry.mark_phase_time(run_id, "paths_first_shown_at")
    write_provenance(run)

    # Refinement loop --------------------------------------------------
    while True:
        feedback = registry.wait_for_path_feedback(run_id)
        if feedback is None:
            return

        kind = feedback.get("kind")
        message = feedback.get("message", "").strip()
        registry.append_log(
            run_id, f"  [PATHS] Human feedback received ({kind}, {len(message)} chars)"
        )

        conversation = list(run.path_conversation or [])
        conversation.append({"role": "user", "content": message})

        result = await runner_for(run).run(
            starting_agent=path_agent,
            input=conversation,
            max_turns=MAX_PATH_TURNS,
            run_config=run_config,
            hooks=LoggingHooks(run_id),
        )
        run.path_conversation = result.to_input_list()

        final = getattr(result, "final_output", None)
        if final is not None and hasattr(final, "model_dump"):
            run.paths_output = final.model_dump()
        elif isinstance(final, dict):
            run.paths_output = final
        _record_path_version(run, "regeneration" if kind == "refine" else "final_save")

        if kind == "proceed":
            _ensure_json_file(run, "paths.json", run.paths_output, "paths_output_path")
            registry.mark_phase_time(run_id, "paths_completed_at")
            # The agent should have called save_paths_output during this turn;
            # if it did, paths_output_path will be populated. Either way we
            # finalise here and start the manuscript stage.
            registry.set_path_phase_state(run_id, "done")
            registry.append_log(run_id, "Phase 3 — Path Generation complete.")
            write_provenance(run)
            # Auto-launch recommendations in a fresh thread so this one exits.
            threading.Thread(
                target=run_recommendations_phase, args=(run_id,), daemon=True
            ).start()
            return
        write_provenance(run)


def run_paths_phase(run_id: str) -> None:
    try:
        current_run_id.set(run_id)
        asyncio.run(_run_paths_async(run_id))
    except Exception as e:
        registry.append_log(run_id, f"[PATHS ERROR] {e!r}")
        registry.append_log(run_id, traceback.format_exc())
        registry.set_path_phase_state(run_id, "error")
        safe_write_provenance(run_id)


# ---------------------------------------------------------------------------
# Manuscript gate: the recommendations manuscript
# ---------------------------------------------------------------------------


def _capture_recs(run, result) -> None:
    final = getattr(result, "final_output", None)
    if final is not None and hasattr(final, "model_dump"):
        run.recommendations_output = final.model_dump()
    elif isinstance(final, dict):
        run.recommendations_output = final


def _record_recs_version(run, trigger: str) -> None:
    """Keep every manuscript version and make recommendations.json the latest."""
    if run.recommendations_output is None:
        return
    run.recommendations_versions.append({
        "version": len(run.recommendations_versions) + 1,
        "trigger": trigger,
        "generated_at": utc_now(),
        "recommendations": json.loads(json.dumps(run.recommendations_output, default=str)),
    })
    out_dir = run_output_dir(run)
    if out_dir and os.path.isdir(out_dir):
        path = os.path.join(out_dir, "recommendations.json")
        with open(path, "w") as f:
            json.dump(run.recommendations_output, f, indent=2)
        run.recommendations_output_path = path


def format_send_back_message(instructions: str) -> str:
    return "\n".join([
        "The human reviewer has read the recommendations manuscript and sent it "
        "back. It is NOT accepted. Revise it according to these instructions:",
        instructions.strip(),
        "Keep everything the instructions do not ask you to change. Then build the "
        "complete revised RecommendationResult and call save_recommendations_output "
        "with it, exactly as before.",
    ])


async def _run_recommendations_async(run_id: str) -> None:
    run = registry.get(run_id)
    if run is None:
        return

    registry.set_recs_phase_state(run_id, "running")
    registry.append_log(run_id, "Phase 4 — Recommendations starting.")

    recs_agent = build_recommendations_agent()
    register_framework_agent(run_id, recs_agent.name, "recommendations")
    registry.mark_phase_time(run_id, "recommendations_started_at")
    run_config = run_config_for(run)  # the run's own OpenAI key

    result = await runner_for(run).run(
        starting_agent=recs_agent,
        input=(
            "Read the remediation paths, the scenario, and the system spec if "
            "available, then produce and save the final RecommendationResult."
        ),
        max_turns=MAX_RECOMMENDATIONS_TURNS,
        run_config=run_config,
        hooks=LoggingHooks(run_id),
    )
    run.recs_conversation = result.to_input_list()
    _capture_recs(run, result)
    _record_recs_version(run, "initial")

    # Acceptance gate: the run is not complete until a reviewer accepts the
    # manuscript. A send-back regenerates it with the reviewer's instructions.
    while True:
        registry.set_recs_phase_state(run_id, "awaiting_acceptance")
        write_provenance(run)
        registry.append_log(
            run_id,
            f"Phase 4 — Manuscript v{len(run.recommendations_versions)} ready; "
            "awaiting the reviewer's Accept or Send back.",
        )
        decision = registry.wait_for_recs_decision(run_id)
        if decision is None:
            return
        if decision.get("kind") == "accept":
            registry.mark_phase_time(run_id, "manuscript_accepted_at")
            rag.cleanup_run(run)  # RAG hook (before "done", so the record includes it)
            registry.set_recs_phase_state(run_id, "done")
            prov_path = write_provenance(run)
            registry.append_log(run_id, "Phase 4 — Manuscript accepted. Run complete.")
            registry.append_log(run_id, f"[PROVENANCE] Final record written to {prov_path}")
            return

        registry.set_recs_phase_state(run_id, "running")
        registry.append_log(run_id, "  [MANUSCRIPT] Sent back by reviewer; regenerating.")
        previous = json.dumps(run.recommendations_output, sort_keys=True, default=str)
        message = decision.get("message", "")
        for attempt in (1, 2):
            conversation = list(run.recs_conversation or [])
            conversation.append({"role": "user", "content": message})
            result = await runner_for(run).run(
                starting_agent=recs_agent,
                input=conversation,
                max_turns=MAX_RECOMMENDATIONS_TURNS,
                run_config=run_config,
                hooks=LoggingHooks(run_id),
            )
            run.recs_conversation = result.to_input_list()
            _capture_recs(run, result)
            unchanged = json.dumps(run.recommendations_output, sort_keys=True, default=str) == previous
            if not unchanged or attempt == 2:
                break
            # An unchanged "revision" means the instructions were not applied
            # (for example, a save failed and the old manuscript came back).
            registry.append_log(run_id, "  [MANUSCRIPT] Revision identical to the previous "
                                        "version; asking the agent once more.")
            message = (
                "Your revision is identical to the previous version, so the reviewer's "
                "instructions were not applied. Apply them now and return the revised "
                "RecommendationResult.\n\n" + decision.get("message", "")
            )
        _record_recs_version(run, "revision")
        if unchanged:
            run.recommendations_versions[-1]["unchanged_from_previous"] = True
            registry.append_log(run_id, "  [MANUSCRIPT] WARNING: this version is identical to the "
                                        "previous one; the instructions were not applied. "
                                        "Send it back again or accept it as it is.")


def run_recommendations_phase(run_id: str) -> None:
    try:
        current_run_id.set(run_id)
        asyncio.run(_run_recommendations_async(run_id))
    except Exception as e:
        registry.append_log(run_id, f"[RECS ERROR] {e!r}")
        registry.append_log(run_id, traceback.format_exc())
        registry.set_recs_phase_state(run_id, "error")
        safe_write_provenance(run_id)


# Helper used by the Flask routes when serialising user feedback into a
# single follow-up message for the agent.


def format_refine_message(deleted_ids: list[int], comments: dict, free_text: str) -> str:
    """Build the user message to send to the path agent on Refine."""
    lines = ["The user has reviewed your proposed paths. Please revise."]
    if deleted_ids:
        lines.append(
            f"Delete these paths entirely: {', '.join(f'#{i}' for i in deleted_ids)}."
        )
    if comments:
        lines.append("Per-path comments:")
        for pid, comment in comments.items():
            comment = (comment or "").strip()
            if comment:
                lines.append(f"  - Path #{pid}: {comment}")
    if free_text and free_text.strip():
        lines.append(f"General feedback: {free_text.strip()}")
    lines.append(
        "Present the revised path set in the same format. Do NOT call "
        "save_paths_output yet — wait for the next user message."
    )
    return "\n".join(lines)


def format_proceed_message(kept_paths: list[dict] | None, free_text: str = "") -> str:
    lines = ["proceed"]
    if kept_paths:
        lines.append(
            "The human kept the following curated set; save EXACTLY this set "
            "(plus your strategic_guidance) — do not invent or drop paths."
        )
        lines.append(json.dumps({"kept_paths": kept_paths}, indent=2))
    if free_text and free_text.strip():
        lines.append(f"Final notes: {free_text.strip()}")
    lines.append(
        "Now build the complete PathGenerationResult JSON and call "
        "save_paths_output."
    )
    return "\n".join(lines)
