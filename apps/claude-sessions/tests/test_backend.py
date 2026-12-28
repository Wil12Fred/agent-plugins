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


GATEWAY_ENV = {
    "AGENT_BACKEND": "gateway:responses",
    "CLAUDE_SESSIONS_GATEWAY_URL": "http://127.0.0.1:4140",
    "MODEL_GATEWAY_KEY": "gw-test-key",
}
DESCRIBED = {
    "name": "responses",
    "model": "model-r",
    "tiers": {"large": "model-r", "medium": "model-m", "small": "model-s"},
    "full_fidelity": False,
}


def _describe(seen: list[tuple[str, str, str]]) -> object:
    def describe(url: str, key: str, profile: str) -> dict[str, object]:
        seen.append((url, key, profile))
        return dict(DESCRIBED)

    return describe


def test_a_gateway_profile_sets_the_child_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule (acceptance 5/6): a gateway:<profile> child gets the base URL with the profile,
    the gateway key as bearer, an empty API key, the three tiers, and - for a model the
    client was not built for - the switches that stop what it rejects."""
    seen: list[tuple[str, str, str]] = []
    monkeypatch.setattr(backend, "describe_profile", _describe(seen))
    values = dict(GATEWAY_ENV)
    child = backend.worker_environment(values)
    assert seen == [("http://127.0.0.1:4140", "gw-test-key", "responses")]
    assert child["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:4140/profiles/responses"
    assert child["ANTHROPIC_AUTH_TOKEN"] == "gw-test-key"
    assert child["ANTHROPIC_API_KEY"] == ""
    assert child["ANTHROPIC_MODEL"] == "model-r"
    assert child["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "model-s"
    assert child["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "model-m"
    assert child["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"] == "1"


def test_a_full_fidelity_profile_keeps_the_client_features(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Control: the vendor's own models through the gateway keep betas and thinking."""
    monkeypatch.setattr(
        backend, "describe_profile", lambda *_: {**DESCRIBED, "full_fidelity": True}
    )
    child = backend.worker_environment(dict(GATEWAY_ENV))
    assert "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS" not in child


def test_a_gateway_child_leaves_the_caller_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule (acceptance 6): the variables go to the child only; a plain session started
    afterwards from the same process has none of them."""
    monkeypatch.setattr(backend, "describe_profile", _describe([]))
    for key, value in GATEWAY_ENV.items():
        monkeypatch.setenv(key, value)
    child = backend.worker_environment()
    assert child["ANTHROPIC_BASE_URL"].endswith("/profiles/responses")
    import os

    assert "ANTHROPIC_BASE_URL" not in os.environ and "ANTHROPIC_MODEL" not in os.environ
    monkeypatch.delenv("AGENT_BACKEND")
    assert backend.worker_environment() == {}


@pytest.mark.parametrize(
    ("profile_model", "requested", "disabled", "window"),
    [
        ("qwen3-coder:30b", "", True, "65536"),
        ("qwen3-coder:30b", "opus", False, None),
        ("opus", "qwen3-coder:30b", True, None),
        ("opus", "", False, None),
    ],
)
def test_gateway_applies_qwen_settings_to_the_selected_model(
    monkeypatch: pytest.MonkeyPatch,
    profile_model: str,
    requested: str,
    disabled: bool,
    window: str | None,
) -> None:
    """Rule: only Qwen disables Artifacts and only the described model gets its window."""
    from claude_sessions import delivery

    monkeypatch.setattr(
        backend,
        "describe_profile",
        lambda *_: {**DESCRIBED, "model": profile_model, "context_window": 65536},
    )
    for key in ("CLAUDE_SESSIONS_GATEWAY_URL", "MODEL_GATEWAY_KEY"):
        monkeypatch.setenv(key, GATEWAY_ENV[key])
    child = delivery._runtime_environment(requested, "gateway:responses")
    assert child.get("CLAUDE_CODE_DISABLE_ARTIFACT") == ("1" if disabled else None)
    assert child.get("CLAUDE_CODE_MAX_CONTEXT_TOKENS") == window


def test_qwen_direct_launch_and_reopen_disable_artifacts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: the local Qwen launch and reopen preserve Ollama's window and omit Artifacts."""
    from claude_sessions import delivery

    monkeypatch.setattr(backend, "_running_context_length", lambda *_: "32768")
    model = "qwen3-coder:30b"
    for child in (delivery._runtime_environment(model, ""), backend.local_environment(model)):
        assert child["CLAUDE_CODE_DISABLE_ARTIFACT"] == "1"
        assert child["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "32768"
    assert "CLAUDE_CODE_DISABLE_ARTIFACT" not in delivery._runtime_environment("opus", "")


def test_new_with_a_gateway_backend_sets_only_that_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule: `new --backend gateway:<profile>` puts the variables on that one command line."""
    from claude_sessions import delivery

    monkeypatch.setattr(backend, "describe_profile", _describe([]))
    for key in ("CLAUDE_SESSIONS_GATEWAY_URL", "MODEL_GATEWAY_KEY"):
        monkeypatch.setenv(key, GATEWAY_ENV[key])
    found = delivery._runtime_environment("", "gateway:responses")
    assert found["ANTHROPIC_AUTH_TOKEN"] == "gw-test-key"
    assert delivery._runtime_environment("", "") == {}
    with pytest.raises(Exception, match="gateway:<profile>"):
        delivery._runtime_environment("", "gateway:")


@pytest.mark.parametrize(
    ("env", "said"),
    [
        ({"AGENT_BACKEND": "gateway:"}, "names no profile"),
        ({"AGENT_BACKEND": "gateway:p", "MODEL_GATEWAY_KEY": "k"}, "GATEWAY_URL"),
        (
            {"AGENT_BACKEND": "gateway:p", "CLAUDE_SESSIONS_GATEWAY_URL": "http://127.0.0.1:1"},
            "MODEL_GATEWAY_KEY",
        ),
    ],
)
def test_a_gateway_backend_refuses_rather_than_guesses(env: dict[str, str], said: str) -> None:
    """Rule: no default address, key or profile; each refusal names its fix."""
    with pytest.raises(ConfigError, match=said):
        backend.configure_environment(dict(env))
