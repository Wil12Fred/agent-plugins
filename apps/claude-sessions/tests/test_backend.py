from __future__ import annotations

import pytest
from opscore.errors import ConfigError

from claude_sessions import backend


def test_claude_code_is_the_safe_default() -> None:
    selected = backend.current({})
    assert selected.name == backend.CLAUDE_CODE
    assert selected.model_option() is None


def test_ollama_requires_a_model() -> None:
    with pytest.raises(ConfigError, match="AGENT_MODEL"):
        backend.current({"AGENT_BACKEND": "ollama"})


def test_ollama_configures_anthropic_compatibility() -> None:
    environ = {
        "AGENT_BACKEND": "ollama",
        "AGENT_MODEL": "qwen3-coder:30b",
        "OLLAMA_CONTEXT_LENGTH": "65536",
    }
    selected = backend.configure_environment(environ)
    assert selected.model_option() == ("--model", "qwen3-coder:30b")
    assert environ["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:11434"
    assert environ["ANTHROPIC_AUTH_TOKEN"] == "ollama"
    assert environ["ANTHROPIC_API_KEY"] == ""


def test_ollama_preloads_when_no_context_fallback_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cold start discovers the server default instead of requiring duplicated config."""
    responses = [
        b'{"models":[]}',
        b'{"response":"","done":true}',
        b'{"models":[{"name":"qwen3-coder:30b","context_length":131072}]}',
    ]

    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return responses.pop(0)

    monkeypatch.setattr(backend, "urlopen", lambda *_args, **_kwargs: Response())
    environ = {"AGENT_BACKEND": "ollama", "AGENT_MODEL": "qwen3-coder:30b"}

    backend.configure_environment(environ)

    assert environ["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "131072"
    assert responses == []


def test_ollama_context_length_is_forwarded_to_claude_code() -> None:
    environ = {
        "AGENT_BACKEND": "ollama",
        "AGENT_MODEL": "model-not-loaded",
        "OLLAMA_CONTEXT_LENGTH": "32768",
    }
    backend.configure_environment(environ)
    assert environ["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "32768"


def test_ollama_uses_the_loaded_model_context_length(monkeypatch: pytest.MonkeyPatch) -> None:
    """The effective Ollama runtime context wins over a stale bridge fallback."""

    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"models":[{"name":"qwen3-coder:30b","context_length":65536}]}'

    monkeypatch.setattr(backend, "urlopen", lambda *_args, **_kwargs: Response())
    environ = {
        "AGENT_BACKEND": "ollama",
        "AGENT_MODEL": "qwen3-coder:30b",
        "OLLAMA_CONTEXT_LENGTH": "32768",
    }

    backend.configure_environment(environ)

    assert environ["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "65536"


def test_non_ollama_backend_does_not_override_claude_context() -> None:
    environ = {
        "AGENT_BACKEND": "claude-code",
        "AGENT_MODEL": "opus",
        "OLLAMA_CONTEXT_LENGTH": "32768",
        "CLAUDE_CODE_MAX_CONTEXT_TOKENS": "200000",
    }
    selected = backend.configure_environment(environ)
    assert selected.model == "opus"
    assert selected.model_option() == ("--model", "opus")
    assert environ["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "200000"


def test_unknown_backend_is_refused() -> None:
    with pytest.raises(ConfigError, match="AGENT_BACKEND"):
        backend.current({"AGENT_BACKEND": "qwen"})
