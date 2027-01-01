"""The effort levels each Claude model takes (switch.MODEL_EFFORTS)."""

from claude_sessions import switch
from claude_sessions.runtime import MODEL_ALIASES, RUNTIME


def test_the_current_aliases_take_every_level() -> None:
    for alias, _ in MODEL_ALIASES:
        assert switch.efforts_of(alias) == switch.EFFORTS


def test_older_models_take_fewer_and_an_unknown_one_all() -> None:
    assert "xhigh" not in switch.efforts_of("claude-opus-4-6")
    assert switch.efforts_of("claude-haiku-4-5") == ()
    assert switch.efforts_of("claude-some-new-model") == switch.EFFORTS


def test_the_listing_offers_each_model_its_own() -> None:
    for model in RUNTIME.models():
        assert model["efforts"] == list(switch.efforts_of(str(model["id"])))
