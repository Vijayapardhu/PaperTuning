"""Where the pipeline gets its LLM credentials.

Two modes exist and only two:

* **standalone** (the CLI / Streamlit path): credentials come from the repo
  `.env`, exactly as before.
* **saas** (`PAPER_SAAS_MODE=1`, set by the orchestrator worker): the worker
  hands the run a single allowlisted key in `PAPER_LLM_API_KEY` plus the
  provider's base URL. The repo `.env` is *not* read, so a SaaS run can never
  fall back to a server-owned key.

There is no implicit fallback between the modes: in SaaS mode a missing key is
a typed error, not an empty string.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv


class LlmConfigError(RuntimeError):
    """Raised when the LLM credential for the active mode is missing."""

    code = "llm_config_missing"

    def __init__(self, message: str) -> None:
        super().__init__(message)


def saas_mode() -> bool:
    return os.environ.get("PAPER_SAAS_MODE") == "1"


def load_env_file(path: str) -> None:
    """Load the repo `.env` for the standalone path only."""
    if saas_mode():
        return
    load_dotenv(path)


def api_key(legacy_name: str) -> str:
    """Return the API key for the active mode, or raise."""
    if saas_mode():
        key = os.environ.get("PAPER_LLM_API_KEY")
        if not key:
            raise LlmConfigError(
                "SaaS run has no PAPER_LLM_API_KEY; the worker must inject the "
                "user's decrypted key"
            )
        return key
    value = os.environ.get(legacy_name)
    if not value:
        raise LlmConfigError(f"{legacy_name} is not set")
    return value


def base_url(legacy_name: str, default: str) -> str:
    if saas_mode():
        injected = os.environ.get("PAPER_LLM_BASE_URL")
        if not injected:
            raise LlmConfigError("SaaS run has no PAPER_LLM_BASE_URL")
        return injected
    return os.environ.get(legacy_name, default)


# ---------------------------------------------------------------------------
# Provider-driven (generic) configuration.
#
# When the orchestrator runs the pipeline it hands over ONE OpenAI-compatible
# endpoint for the provider the user chose — base URL, key, auth style and model
# — so the pipeline never has to infer the client from the model name.
# ---------------------------------------------------------------------------


def llm_base_url() -> str | None:
    """OpenAI-compatible base URL injected for this run, or None (standalone)."""
    return os.environ.get("PAPER_LLM_BASE_URL") or None


def llm_api_key() -> str:
    """API key injected for this run (SaaS), or the PAPER_LLM_API_KEY env var."""
    return api_key("PAPER_LLM_API_KEY")


def llm_auth() -> str:
    """Wire auth style for the run's provider: bearer | x-api-key | x-goog-api-key."""
    return os.environ.get("PAPER_LLM_AUTH", "bearer")


def llm_model() -> str | None:
    return os.environ.get("PAPER_LLM_MODEL") or None


def llm_provider() -> str | None:
    return os.environ.get("PAPER_LLM_PROVIDER") or None