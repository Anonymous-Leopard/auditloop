"""Hosted mode (bring-your-own-key) checks. No network, no API calls.

Runs as a public server does: AUDITLOOP_HOSTED=1 and no server key.
`api_keys.verify_key` is stubbed, and the run worker is replaced by one that
imitates OpenAI rejecting a key, so nothing leaves this machine.

    python -m web_framework_expanded.tests.test_hosted          # from repo root
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time

os.environ["AUDITLOOP_HOSTED"] = "1"          # must be set before the app is imported
os.environ.pop("OPENAI_API_KEY", None)        # a public server has no key of its own
os.environ.pop("AUDITLOOP_PUBLIC_URL", None)  # so the keep-awake thread is not started
os.environ.pop("RENDER_EXTERNAL_URL", None)

import web_framework_expanded.agents_runtime.runner as runner  # noqa: E402
import web_framework_expanded.app as app_module  # noqa: E402
import web_framework_expanded.provenance as provmod  # noqa: E402
from web_framework_expanded import api_keys, keep_awake  # noqa: E402
from web_framework_expanded.agents_runtime import builder  # noqa: E402
from web_framework_expanded.agents_runtime import mock_fixtures as fx  # noqa: E402
from web_framework_expanded.run_registry import RunRegistry, registry  # noqa: E402

TMP_OUT = tempfile.mkdtemp(prefix="auditloop_hosted_")
provmod.OUTPUTS_DIR = TMP_OUT
runner.OUTPUTS_DIR = TMP_OUT

FAKE_KEY = "sk-proj-TESTONLYabcdefghijklmnopqrstuvwxyz0123456789"
REVIEWER = "Test Reviewer"
c = app_module.app.test_client()
STEP = [0]


def step(title: str) -> None:
    STEP[0] += 1
    print(f"\n[{STEP[0]:02d}] {title}")


def ok(cond, msg: str) -> None:
    if not cond:
        print(f"   FAIL  {msg}")
        sys.exit(1)
    print(f"   ok    {msg}")


def form(**extra) -> dict:
    data = {
        "scenario": fx.SCENARIO, "lead_reviewer": REVIEWER,
        "domain_model": "gpt-5", "domain_reasoning": "medium",
        "expert_type": [], "expert_name": [], "expert_tool_description": [],
        "expert_responsibilities": [], "expert_role": [], "expert_model": [], "expert_reasoning": [],
    }
    for a in fx.PANEL:
        data["expert_type"].append(a["type"])
        data["expert_name"].append(a["name"])
        data["expert_tool_description"].append(a["tool_description"])
        data["expert_responsibilities"].append(a.get("responsibilities", ""))
        data["expert_role"].append(a.get("role", ""))
        data["expert_model"].append(a["model"])
        data["expert_reasoning"].append(a["reasoning_effort"] or "")
    data.update(extra)
    return data


def run_id_of(resp) -> str:
    return resp.headers["Location"].rstrip("/").split("/")[-1]


# What the fake worker saw, for the assertions below.
SEEN: dict = {}


def fake_run_audit(run_id: str) -> None:
    """Stand-in for the real worker: build the per-run config the real one
    builds, then fail the way a rejected key fails, logging OpenAI's own
    (partly masked) echo of the key."""
    run = registry.get(run_id)
    rc = api_keys.run_config_for(run)
    SEEN["provider_key"] = getattr(rc.model_provider, "_stored_api_key", None)
    out = os.path.join(TMP_OUT, f"run_{run_id}")
    os.makedirs(out, exist_ok=True)
    run.output_dir = out
    registry.append_log(run_id, f"[ERROR] Error code: 401 - Incorrect API key provided: {FAKE_KEY[:12]}****"
                                f"{FAKE_KEY[-4:]}. Also the raw key {FAKE_KEY} must not survive.")
    registry.mark_error(run_id, f"AuthenticationError: bad key {FAKE_KEY}")
    provmod.write_provenance(run)
    SEEN["done"] = True


def main() -> None:
    real_verify = api_keys.verify_key

    # ------------------------------------------------------------------ 1
    step("Hosted Setup page: key field, no presets")
    page = c.get("/").data.decode()
    ok('name="openai_api_key"' in page and 'type="password"' in page, "password field for the key")
    ok("required for a live run" in page, "page says the key is required (no server key)")
    ok("/presets/" not in page and "Presets" not in page, "no preset panels on the page")
    ok(not any(r.rule.startswith("/presets") for r in app_module.app.url_map.iter_rules()),
       "no /presets routes")
    ok(app_module.app.config.get("MAX_CONTENT_LENGTH") == 25 * 1024 * 1024, "upload cap 25 MB")
    ok('id="load-demo"' in page and "LLM Expert 1" in page and "Human Expert" in page,
       "Load demo button with the generic demo panel")
    ok(all(d["title"] in page for d in fx.DEMO_DOCUMENTS) and len(fx.DEMO_DOCUMENTS) == 3,
       "the demo's three context documents are on the page")
    ok("Demo mode" in page and "Mock mode" not in page, "the checkbox is called Demo mode")

    # ------------------------------------------------------------------ 2
    step("Live run without a key is refused; a demo run needs none")
    before = len(registry._runs)
    r = c.post("/run", data=form())
    ok(r.status_code == 400 and b"Enter your OpenAI API key" in r.data, "live run, no key → 400")
    ok(len(registry._runs) == before, "no run was created")

    app_module.run_audit = lambda run_id: None  # nothing should run in this step
    r = c.post("/run", data=form(mock_mode="1"))
    ok(r.status_code == 302, "demo run without a key → accepted")
    ok(registry.get(run_id_of(r)).api_key is None, "demo run holds no key")
    r = c.post("/run", data=form(mock_mode="1", openai_api_key=FAKE_KEY))
    ok(registry.get(run_id_of(r)).api_key is None, "a key sent with a demo run is not kept")

    # ------------------------------------------------------------------ 3
    step("A rejected key fails at submit, before any run exists")
    api_keys.verify_key = lambda key, models: "OpenAI rejected this API key. (stub)"
    before = len(registry._runs)
    r = c.post("/run", data=form(openai_api_key=FAKE_KEY))
    ok(r.status_code == 400 and b"OpenAI rejected this API key" in r.data, "bad key → 400 with the reason")
    ok(len(registry._runs) == before, "no run was created")

    checked = {}

    def accept(key, models):
        checked["models"] = set(models)
        return None
    api_keys.verify_key = accept

    # ------------------------------------------------------------------ 4
    step("A good key reaches the run's model provider, and only there")
    app_module.run_audit = fake_run_audit
    r = c.post("/run", data=form(openai_api_key=FAKE_KEY))
    ok(r.status_code == 302, "live run with a key → accepted")
    ok("gpt-5" in checked["models"] and {a["model"] for a in fx.PANEL} <= checked["models"],
       "verified against the framework model and every expert model")
    run_id = run_id_of(r)
    end = time.time() + 10
    while not SEEN.get("done") and time.time() < end:
        time.sleep(0.05)
    ok(SEEN.get("done"), "worker ran")
    ok(SEEN.get("provider_key") == FAKE_KEY, "run_config_for(run) carries the run's own key")

    # ------------------------------------------------------------------ 5
    step("The key never appears in anything a person can see or download")
    run = registry.get(run_id)
    status = c.get(f"/run/{run_id}/status").data.decode()
    run_page = c.get(f"/run/{run_id}").data.decode()
    prov = c.get(f"/run/{run_id}/provenance.json").data.decode()
    secret_bits = (FAKE_KEY, FAKE_KEY[:20], FAKE_KEY[-12:])
    for label, text in (("/status", status), ("run page", run_page), ("provenance.json", prov),
                        ("logs", "\n".join(run.logs)), ("error", run.error or ""), ("repr(run)", repr(run))):
        ok(not any(b in text for b in secret_bits), f"no key in {label}")
    ok("sk-…[redacted]" in "\n".join(run.logs), "OpenAI's own echo of the key is redacted")
    json.loads(prov)
    ok(run.api_key is None and run.key_expires_at is None, "key dropped when the run failed")

    # ------------------------------------------------------------------ 6
    step("Keys are dropped when a run completes, on a phase error, and after 24 hours")
    app_module.run_audit = lambda run_id: None
    ids = [run_id_of(c.post("/run", data=form(openai_api_key=FAKE_KEY))) for _ in range(3)]
    ok(all(registry.get(i).api_key == FAKE_KEY for i in ids), "three live runs hold their key")
    registry.set_recs_phase_state(ids[0], "done")
    ok(registry.get(ids[0]).api_key is None, "manuscript accepted → key dropped")
    registry.set_path_phase_state(ids[1], "error")
    ok(registry.get(ids[1]).api_key is None, "path phase error → key dropped")
    registry.get(ids[2]).key_expires_at = time.time() - 1
    ok(api_keys.run_key(registry.get(ids[2])) is None, "expired key is not used")
    try:
        api_keys.run_config_for(registry.get(ids[2]))
        ok(False, "live run without a usable key must not start a model call")
    except RuntimeError as e:
        ok("Start a new run" in str(e), "expired key → clear error, no model call")
    c.post("/run", data=form(mock_mode="1"))  # any new run sweeps expired keys
    ok(registry.get(ids[2]).api_key is None, "expired key swept from memory")

    # ------------------------------------------------------------------ 7
    step("Expert tools and framework runs all receive the run's config")
    captured = []
    real_as_tool = builder.Agent.as_tool

    def spy(self, *args, **kwargs):
        captured.append(kwargs.get("run_config"))
        return real_as_tool(self, *args, **kwargs)
    builder.Agent.as_tool = spy
    try:
        live = registry.create(scenario="x", agents_config=[], api_key=FAKE_KEY)
        rc = api_keys.run_config_for(live)
        runner._build_experts(fx.PANEL, "gpt-5", "medium", run_config=rc)
    finally:
        builder.Agent.as_tool = real_as_tool
    ok(len(captured) == len(fx.PANEL) and all(x is rc for x in captured),
       f"all {len(fx.PANEL)} expert tools (LLM and human relay) got the run's config")
    mock_run = registry.create(scenario="x", agents_config=[], mock=True)
    ok(type(api_keys.run_config_for(mock_run).model_provider).__name__ != "OpenAIProvider",
       "demo run: no key-bearing provider")

    # ------------------------------------------------------------------ 8
    step("redact() and tracing")
    samples = {
        "Incorrect API key provided: sk-proj-********************abcd.": "abcd",
        f"key={FAKE_KEY}": FAKE_KEY[8:],
        "sk-TESTONLY1234567890abcdef": "1234567890",
    }
    for text, secret in samples.items():
        ok(secret not in api_keys.redact(text), f"masked: {text[:40]}…")
    ok(api_keys.redact("SHA-256 and sk-learn stay readable") == "SHA-256 and sk-learn stay readable",
       "ordinary text untouched")
    from agents.tracing import get_trace_provider
    from web_framework_expanded.agents_runtime.model_capture import ModelCallRecorder
    procs = get_trace_provider()._multi_processor._processors
    ok(len(procs) == 1 and isinstance(procs[0], ModelCallRecorder),
       "hosted: only the local recorder; no trace is exported to OpenAI")

    # ------------------------------------------------------------------ 9
    step("Keep awake while a run is unfinished (no network)")
    ok(c.get("/healthz").data == b"ok", "/healthz answers ok")
    ok(keep_awake.public_url() is None and not keep_awake.start(),
       "no public address known → no keep-awake thread")
    reg = RunRegistry()  # a fresh registry, so earlier steps' runs do not count
    pings = []
    url = "https://example.invalid"

    def stub(u):
        pings.append(u)
    ok(not keep_awake.tick(reg, url, stub) and not pings, "no runs → no ping")
    live = reg.create(scenario="x", agents_config=[], api_key=FAKE_KEY)
    demo = reg.create(scenario="x", agents_config=[], mock=True)
    ok(keep_awake.tick(reg, url, stub) and pings == [url], "an unfinished run → one ping")
    reg.set_recs_phase_state(live.id, "done")
    ok(keep_awake.tick(reg, url, stub), "a demo run still unfinished → still pings")
    reg.mark_error(demo.id, "stopped")
    ok(not keep_awake.tick(reg, url, stub), "completed and failed runs → no ping")
    old = reg.create(scenario="x", agents_config=[], mock=True)
    old.created_at = "2000-01-01T00:00:00+00:00"
    ok(not keep_awake.tick(reg, url, stub), "a run older than 24 hours → no ping")
    os.environ["RENDER_EXTERNAL_URL"] = "https://auditloop-example.onrender.com/"
    ok(keep_awake.public_url() == "https://auditloop-example.onrender.com", "Render's address is picked up")
    os.environ.pop("RENDER_EXTERNAL_URL")

    api_keys.verify_key = real_verify
    print("\nALL 9 STEPS PASSED")


if __name__ == "__main__":
    main()
