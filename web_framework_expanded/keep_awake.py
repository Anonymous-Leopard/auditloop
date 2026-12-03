"""Keep a public server awake while a review is unfinished.

Free hosting (for example Render's free tier) puts a server to sleep after
about 15 minutes without visitors, and a sleeping server loses every run held
in memory. A visitor who closed the tab mid-run would then lose a review they
may already have paid OpenAI for. So while any run is unfinished, a background
thread visits the server's own public address every few minutes, which counts
as a visit. When no run is unfinished it stops, and the server can sleep.

It runs only on a public server (AUDITLOOP_HOSTED=1) that knows its public
address: AUDITLOOP_PUBLIC_URL, or RENDER_EXTERNAL_URL, which Render sets.
"""

from __future__ import annotations

import os
import threading
import time
import urllib.request
from datetime import datetime

INTERVAL_S = 10 * 60      # Render sleeps after 15 minutes without visits
MAX_AGE_S = 24 * 3600     # the same limit as for API keys (api_keys.KEY_TTL_HOURS)
TIMEOUT_S = 10

_started = False
_lock = threading.Lock()


def public_url() -> str | None:
    """The server's own public address, if known."""
    url = (os.environ.get("AUDITLOOP_PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip()
    return url.rstrip("/") or None


def _age_seconds(run, now: float) -> float | None:
    try:
        return now - datetime.fromisoformat(run.created_at).timestamp()
    except (TypeError, ValueError):
        return None


def unfinished(run, now: float | None = None) -> bool:
    """A run (live or demo) that has neither completed nor failed, started under 24 hours ago."""
    if run.state == "error" or run.path_phase_state == "error":
        return False
    if run.recommendations_phase_state in ("done", "error"):
        return False
    age = _age_seconds(run, now if now is not None else time.time())
    return age is None or age < MAX_AGE_S


def ping(url: str) -> None:
    """Visit the server's own /healthz; any failure is ignored."""
    try:
        with urllib.request.urlopen(url + "/healthz", timeout=TIMEOUT_S) as resp:
            resp.read(16)
    except Exception:
        pass


def tick(registry, url: str, pinger=ping, now: float | None = None) -> bool:
    """One check: visit the server if any run is unfinished. Returns whether it did."""
    if any(unfinished(run, now) for run in registry.all_runs()):
        pinger(url)
        return True
    return False


def _loop(registry, url: str) -> None:
    while True:
        time.sleep(INTERVAL_S)
        try:
            tick(registry, url)
        except Exception:
            pass  # never let the keep-awake thread die


def start() -> bool:
    """Start the background thread once. Returns False when no public address is known."""
    global _started
    url = public_url()
    if not url:
        return False
    with _lock:
        if _started:
            return True
        _started = True
    from web_framework_expanded.run_registry import registry  # imported late: avoids a cycle
    threading.Thread(target=_loop, args=(registry, url), daemon=True, name="keep-awake").start()
    return True
