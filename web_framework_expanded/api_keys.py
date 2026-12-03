"""Bring-your-own-key: which OpenAI key a run uses, and keeping it out of every record.

A run uses the OpenAI API key entered on the Setup page. If none was entered,
it falls back to the server's OPENAI_API_KEY (when running locally, or on a
private copy of the server that has its own key).

The entered key lives only on the in-memory Run object: never in
provenance.json, the logs, the /status payload or the run page. It is
dropped when the run completes or fails, and in any case after
KEY_TTL_HOURS. Anything that looks like a key is masked (``redact``) before
it reaches a log line or an error message.

On a public server (AUDITLOOP_HOSTED=1) there is no server key, so every
live run needs the visitor's key; demo runs need none. Traces then stay on
the server (see agents_runtime/model_capture.py).

This module imports nothing from the registry, so the registry can use
``redact`` without an import cycle.
"""

from __future__ import annotations

import os
import re
import time

HOSTED = os.environ.get("AUDITLOOP_HOSTED", "").strip().lower() in {"1", "true", "yes", "on"}
KEY_TTL_HOURS = 24
VERIFY_TIMEOUT_S = 15.0

# Matches real keys (sk-..., sk-proj-...) and OpenAI's own masked echo of a
# key in error messages (e.g. "sk-proj-********abcd").
_KEY_RE = re.compile(r"sk-[A-Za-z0-9_\-*.]{6,}")


def server_key() -> str | None:
    """The server's own key, if it has one (a public server has none)."""
    key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    return key or None


def clean_form_key(value: str | None) -> str | None:
    key = (value or "").strip()
    return key or None


def key_expiry() -> float:
    return time.time() + KEY_TTL_HOURS * 3600


def run_key(run) -> str | None:
    """The key a run's model calls use: its own (unless expired), else the server's."""
    key = getattr(run, "api_key", None)
    expires = getattr(run, "key_expires_at", None)
    if key and expires is not None and time.time() > expires:
        key = None
    return key or server_key()


def redact(text):
    """Mask anything shaped like an OpenAI key."""
    if not isinstance(text, str) or "sk-" not in text:
        return text
    return _KEY_RE.sub("sk-…[redacted]", text)


def verify_key(key: str, models) -> str | None:
    """Check the key before a run starts, so a bad key fails at once rather
    than minutes into the run. One cheap `models.retrieve` per distinct model.

    Returns None when the key can use every model, else a message for the page.
    """
    import openai
    from openai import OpenAI

    from web_framework_expanded.config import FRAMEWORK_MODEL

    client = OpenAI(api_key=key, timeout=VERIFY_TIMEOUT_S, max_retries=1)
    for model in sorted(set(models)):
        try:
            client.models.retrieve(model)
        except openai.AuthenticationError:
            return ("OpenAI rejected this API key. Check that it was copied in full and is still "
                    "active (platform.openai.com → API keys).")
        except (openai.NotFoundError, openai.PermissionDeniedError):
            if model == FRAMEWORK_MODEL:
                return (f"This API key cannot use {model}, which the Orchestrator, Path Generation "
                        "and Recommendations agents always use. Use a key from an OpenAI project "
                        f"with access to {model}.")
            return (f"This API key cannot use {model}. Choose another model for the experts that "
                    f"use it, or use a key with access to {model}.")
        except openai.APIConnectionError:
            return "Could not reach OpenAI to check the API key. Try again in a moment."
        except openai.APIError as e:
            return redact(f"OpenAI returned an error while checking the API key: {e}")
    return None


def run_config_for(run):
    """The RunConfig for every Runner.run of this run and for its expert tools.

    With a key, the run gets its own model provider, so concurrent runs with
    different visitors' keys never share a client. Created fresh in each
    phase's thread, as the SDK default is.
    """
    from agents import RunConfig
    from agents.models.openai_provider import OpenAIProvider

    kwargs = {"tracing_disabled": False, "group_id": run.id}
    if not getattr(run, "mock", False):
        key = run_key(run)
        if not key:
            raise RuntimeError(
                "This run no longer holds an OpenAI API key (keys are kept for at most "
                f"{KEY_TTL_HOURS} hours, and are dropped when a run ends). Start a new run."
            )
        kwargs["model_provider"] = OpenAIProvider(api_key=key)
    return RunConfig(**kwargs)
