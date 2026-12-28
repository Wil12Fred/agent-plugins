"""Agent backend selection for worker sessions."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass
from urllib.error import URLError
from urllib.request import Request, urlopen

from opscore.errors import ConfigError

from claude_sessions import config

BACKEND_ENV = "AGENT_BACKEND"
MODEL_ENV = "AGENT_MODEL"
OLLAMA_BASE_URL_ENV = "AGENT_OLLAMA_BASE_URL"
OLLAMA_AUTH_TOKEN_ENV = "AGENT_OLLAMA_AUTH_TOKEN"
OLLAMA_CONTEXT_LENGTH_ENV = "OLLAMA_CONTEXT_LENGTH"
CLAUDE_MAX_CONTEXT_ENV = "CLAUDE_CODE_MAX_CONTEXT_TOKENS"
CLAUDE_DISABLE_ARTIFACT_ENV = "CLAUDE_CODE_DISABLE_ARTIFACT"
CLAUDE_CODE = "claude-code"
OLLAMA = "ollama"
GATEWAY_PREFIX = "gateway:"
BACKENDS = frozenset({CLAUDE_CODE, OLLAMA})
TIER_VARIABLES = {
    "large": "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "medium": "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "small": "ANTHROPIC_DEFAULT_HAIKU_MODEL",
}
"""The client's three model aliases (docs: code.claude.com/docs/en/model-config)."""
NON_VENDOR_SWITCHES = {
    "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
    "CLAUDE_CODE_DISABLE_ADAPTIVE_THINKING": "1",
    "CLAUDE_CODE_DISABLE_STRUCTURED_OUTPUTS": "1",
}
"""What stops the client sending what a model it was not built for rejects
(docs: code.claude.com/docs/en/env-vars, read 2026-12-08)."""
GATEWAY_ENVIRONMENT = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    CLAUDE_MAX_CONTEXT_ENV,
    CLAUDE_DISABLE_ARTIFACT_ENV,
    *TIER_VARIABLES.values(),
    *NON_VENDOR_SWITCHES,
)
WORKER_ENVIRONMENT = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    CLAUDE_MAX_CONTEXT_ENV,
    CLAUDE_DISABLE_ARTIFACT_ENV,
    "OLLAMA_CONTEXT_LENGTH",
)


def qwen_environment(model: str) -> dict[str, str]:
    """Artifacts belong to Claude Code's cloud-backed sessions."""
    return {CLAUDE_DISABLE_ARTIFACT_ENV: "1"} if model.lower().startswith("qwen") else {}


def _running_context_length(model: str, base_url: str) -> str | None:
    """Read the context length negotiated by Ollama for the loaded model.

    Ollama exposes the effective runtime context in ``/api/ps``.  This is the
    source of truth; a configured value is only a fallback for the
    short interval before the model has been loaded.
    """
    try:
        with urlopen(f"{base_url.rstrip('/')}/api/ps", timeout=1) as response:  # noqa: S310 - configured local URL
            payload = json.load(response)
    except (OSError, URLError, json.JSONDecodeError):
        return None

    models = payload.get("models", []) if isinstance(payload, dict) else []
    for loaded in models:
        if not isinstance(loaded, dict):
            continue
        if loaded.get("name") != model and loaded.get("model") != model:
            continue
        context_length = loaded.get("context_length")
        if isinstance(context_length, int) and context_length > 0:
            return str(context_length)
    return None


def _preload_model(model: str, base_url: str) -> bool:
    """Load a model so Ollama can report its effective runtime context.

    The empty generation produces no learner-visible output. Ollama applies its server
    default (``OLLAMA_CONTEXT_LENGTH``) while loading the model, which lets the following
    ``/api/ps`` call discover that value without duplicating it in the configuration.
    """
    payload = json.dumps(
        {"model": model, "prompt": "", "stream": False, "keep_alive": "10m"}
    ).encode()
    request = Request(
        f"{base_url.rstrip('/')}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=300) as response:  # noqa: S310 - configured local URL
            response.read()
    except (OSError, URLError, json.JSONDecodeError):
        return False
    return True


@dataclass(frozen=True)
class AgentBackend:
    """The validated backend and model used to launch worker sessions."""

    name: str
    model: str | None

    @property
    def uses_ollama(self) -> bool:
        return self.name == OLLAMA

    @property
    def profile(self) -> str:
        """The model-gateway profile of a ``gateway:<profile>`` backend, else ``""``."""
        return self.name.removeprefix(GATEWAY_PREFIX) if self.uses_profile else ""

    @property
    def uses_profile(self) -> bool:
        return self.name.startswith(GATEWAY_PREFIX)

    def model_option(self) -> tuple[str, str] | None:
        if self.model is None:
            return None
        return ("--model", self.model)


def current(environ: MutableMapping[str, str] | None = None) -> AgentBackend:
    """Read and validate the backend configuration."""
    values = os.environ if environ is None else environ
    found = config.load(values)
    name = str(found["backend"]).strip()
    if not name.startswith(GATEWAY_PREFIX):
        name = name.lower()
    elif not name.removeprefix(GATEWAY_PREFIX).strip():
        raise ConfigError(
            f"backend ({BACKEND_ENV}) {name!r} names no profile",
            detail="write gateway:<profile>, a profile of model-gateway's configuration",
        )
    if name not in BACKENDS and not name.startswith(GATEWAY_PREFIX):
        choices = ", ".join(sorted(BACKENDS)) + f", {GATEWAY_PREFIX}<profile>"
        raise ConfigError(
            f"backend ({BACKEND_ENV}) must be one of {choices}, got {name!r}",
            detail="set `backend` in the config file, or CLAUDE_SESSIONS_BACKEND",
        )
    model = str(found["worker_model"]).strip() or None
    if name == OLLAMA and not model:
        raise ConfigError(
            f"worker_model ({MODEL_ENV}) is required when backend is ollama",
            detail="set `worker_model` in the config file, or CLAUDE_SESSIONS_WORKER_MODEL",
        )
    return AgentBackend(name=name, model=model)


def configure_environment(environ: MutableMapping[str, str] | None = None) -> AgentBackend:
    """Configure a child environment for an Ollama worker.

    Callers should pass a copy when they need these variables for one child.
    Mutating the caller's own environment would make ordinary Claude sessions
    inherit the worker's local Ollama provider.
    """
    values = os.environ if environ is None else environ
    selected = current(values)
    if selected.uses_profile:
        values.update(profile_environment(selected.profile, values))
    else:
        values.update(qwen_environment(selected.model or ""))
    if selected.uses_ollama:
        found = config.load(values)
        base_url = str(found["ollama_url"]).strip()
        values["ANTHROPIC_BASE_URL"] = base_url
        values["ANTHROPIC_AUTH_TOKEN"] = str(found["ollama_token"]).strip()
        values["ANTHROPIC_API_KEY"] = ""
        context_length = _running_context_length(selected.model or "", base_url)
        if context_length is None:
            context_length = values.get(CLAUDE_MAX_CONTEXT_ENV, "").strip()
        if context_length is None or not context_length:
            context_length = str(found["ollama_context"]).strip()
        if not context_length and _preload_model(selected.model or "", base_url):
            context_length = _running_context_length(selected.model or "", base_url)
        if not context_length:
            raise ConfigError(
                "could not determine Ollama context length",
                detail=(
                    "start Ollama and ensure the model is available, or set "
                    f"{OLLAMA_CONTEXT_LENGTH_ENV} as an explicit fallback"
                ),
            )
        if context_length:
            if not context_length.isdigit() or int(context_length) <= 0:
                raise ConfigError(
                    f"{OLLAMA_CONTEXT_LENGTH_ENV} must be a positive integer",
                    detail=f"set {OLLAMA_CONTEXT_LENGTH_ENV} to the Ollama context length",
                )
            # Claude Code does not know the local Ollama model's metadata and otherwise
            # assumes a large fallback window. Keep its compaction estimate aligned with
            # the actual Ollama server, but only for the Ollama backend.
            values[CLAUDE_MAX_CONTEXT_ENV] = context_length
    return selected


def worker_environment(environ: MutableMapping[str, str] | None = None) -> dict[str, str]:
    """Return only the backend's variables that belong on a worker child process."""
    values = dict(os.environ if environ is None else environ)
    selected = configure_environment(values)
    if selected.uses_profile:
        return {key: values[key] for key in GATEWAY_ENVIRONMENT if key in values}
    if not selected.uses_ollama:
        return qwen_environment(selected.model or "")
    return {key: values[key] for key in WORKER_ENVIRONMENT if key in values}


def describe_profile(url: str, key: str, profile: str) -> dict[str, object]:
    """What model-gateway says about ``profile``: its model, tiers, and whether its models
    take everything the client sends (``full_fidelity``)."""
    request = Request(
        f"{url.rstrip('/')}/profiles/{profile}",
        headers={"Authorization": f"Bearer {key}"},
    )
    try:
        with urlopen(request, timeout=5) as response:  # noqa: S310 - configured local URL
            found = json.load(response)
    except (OSError, URLError, json.JSONDecodeError) as exc:
        raise ConfigError(
            f"model-gateway at {url} did not describe profile {profile!r}: {exc}",
            detail="start `model-gateway serve`, and check the profile name and key",
        ) from exc
    if not isinstance(found, dict) or not found.get("model"):
        raise ConfigError(f"model-gateway at {url}: profile {profile!r} has no model")
    return found


def profile_environment(
    profile: str,
    environ: MutableMapping[str, str] | None = None,
    describe: Callable[[str, str, str], dict[str, object]] | None = None,
    *,
    model: str = "",
) -> dict[str, str]:
    """The variables a ``gateway:<profile>`` child gets, and only that child.

    Never applied to the caller's own environment: a plain session started afterwards must
    reach the client's own backend, not the profile (the same rule as the Ollama worker).
    """
    values = os.environ if environ is None else environ
    found = config.load(values)
    url = str(found["gateway_url"]).strip().rstrip("/")
    if not url:
        raise ConfigError(
            "gateway_url is not set: set CLAUDE_SESSIONS_GATEWAY_URL (a gateway:<profile> backend "
            "needs it)",
            detail="set CLAUDE_SESSIONS_GATEWAY_URL to the address model-gateway serves",
        )
    key_env = str(found["gateway_key_env"]).strip()
    key = values.get(key_env, "").strip()
    if not key:
        raise ConfigError(f"{key_env} is not set (the model-gateway key)")
    # Looked up at call time: a default bound at `def` time could not be replaced.
    described = (describe or describe_profile)(url, key, profile)
    profile_model = str(described["model"])
    child = {
        "ANTHROPIC_BASE_URL": f"{url}/profiles/{profile}",
        "ANTHROPIC_AUTH_TOKEN": key,
        "ANTHROPIC_API_KEY": "",
        "ANTHROPIC_MODEL": profile_model,
        **qwen_environment(model or profile_model),
    }
    window = described.get("context_window")
    if (
        CLAUDE_DISABLE_ARTIFACT_ENV in child
        and (not model or model == profile_model)
        and type(window) is int
        and window > 0
    ):
        child[CLAUDE_MAX_CONTEXT_ENV] = str(window)
    tiers = described.get("tiers")
    if isinstance(tiers, dict):
        for tier, variable in TIER_VARIABLES.items():
            if isinstance(tiers.get(tier), str) and tiers[tier]:
                child[variable] = tiers[tier]
    if not described.get("full_fidelity"):
        child.update(NON_VENDOR_SWITCHES)
    return child


def context_environment(
    model: str, environ: MutableMapping[str, str] | None = None
) -> dict[str, str]:
    """Discover Ollama's effective context for a direct Qwen launch.

    ``claude-sessions new --model qwen...`` does not select the managed worker backend,
    so it must still discover the context from Ollama when the caller supplied the local
    Anthropic-compatible endpoint directly.
    """
    values = os.environ if environ is None else environ
    if not model.lower().startswith("qwen"):
        return {}
    base_url = str(values.get("ANTHROPIC_BASE_URL") or config.get("ollama_url", values)).strip()
    context_length = _running_context_length(model, base_url)
    if context_length is None and _preload_model(model, base_url):
        context_length = _running_context_length(model, base_url)
    if context_length is None:
        context_length = str(values.get(OLLAMA_CONTEXT_LENGTH_ENV, "")).strip()
    if context_length and context_length.isdigit() and int(context_length) > 0:
        return {CLAUDE_MAX_CONTEXT_ENV: context_length}
    return {}


def local_environment(
    model: str, environ: MutableMapping[str, str] | None = None
) -> dict[str, str]:
    """What a session on ``model``, one the local Ollama serves, is started with. Its context is
    asked of Ollama, which loads the model when it has to; unknown, Claude Code assumes one."""
    values = os.environ if environ is None else environ
    found = config.load(values)
    url = str(found["ollama_url"]).strip()
    size = _running_context_length(model, url)
    if size is None and _preload_model(model, url):
        size = _running_context_length(model, url)
    size = size or str(found["ollama_context"]).strip()
    return {
        "ANTHROPIC_BASE_URL": url,
        "ANTHROPIC_AUTH_TOKEN": str(found["ollama_token"]).strip(),
        "ANTHROPIC_API_KEY": "",
        **qwen_environment(model),
        **({CLAUDE_MAX_CONTEXT_ENV: size} if size else {}),
    }


def inferred_environment(
    model: str, environ: MutableMapping[str, str] | None = None
) -> dict[str, str]:
    """Infer the local Ollama provider for a Qwen model when no provider was supplied."""
    values = os.environ if environ is None else environ
    if not model.lower().startswith("qwen"):
        return {}
    configured_base = values.get("ANTHROPIC_BASE_URL", "").strip()
    if configured_base and "127.0.0.1:11434" not in configured_base:
        return {}
    found = config.load(values)
    return {
        "ANTHROPIC_BASE_URL": configured_base or str(found["ollama_url"]).strip(),
        "ANTHROPIC_AUTH_TOKEN": values.get("ANTHROPIC_AUTH_TOKEN", "").strip()
        or str(found["ollama_token"]).strip(),
        "ANTHROPIC_API_KEY": "",
    }


def available(selected: AgentBackend, environ: dict[str, str] | None = None) -> bool:
    """Return whether the selected local backend exposes the requested model."""
    if selected.uses_profile:
        try:
            profile_environment(selected.profile, dict(environ or os.environ))
        except ConfigError:
            return False
        return True
    if not selected.uses_ollama:
        return True
    base_url = str(config.get("ollama_url", environ)).strip().rstrip("/")
    try:
        with urlopen(f"{base_url}/api/tags", timeout=1) as response:  # noqa: S310 - configured local URL
            payload = json.load(response)
    except (OSError, URLError, json.JSONDecodeError):
        return False
    models = payload.get("models", []) if isinstance(payload, dict) else []
    return any(isinstance(model, dict) and model.get("name") == selected.model for model in models)
