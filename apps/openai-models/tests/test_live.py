"""Opt-in: one round trip against the real API. Skips with a reason when unconfigured.

OPENAI_API_KEY=... MODEL_GATEWAY_TEST_OPENAI_MODEL=<model> uv run pytest -m integration
"""

from __future__ import annotations

import json
import os

import pytest
from model_gateway.ports import Message, Profile, Stop, TextDelta, Turn, Usage

from openai_models.backend import Kind

pytestmark = pytest.mark.integration
MODEL = os.environ.get("MODEL_GATEWAY_TEST_OPENAI_MODEL", "")


@pytest.fixture
def live() -> Profile:
    if not os.environ.get("OPENAI_API_KEY") or not MODEL:
        pytest.skip("set OPENAI_API_KEY and MODEL_GATEWAY_TEST_OPENAI_MODEL to run")
    return Profile("live", "openai", MODEL, options={"key_env": "OPENAI_API_KEY"})


def test_a_schema_turn_returns_matching_json(live: Profile) -> None:
    """Rule: a native schema turn answers JSON that parses into the asked shape, and usage
    and a stop reason arrive."""
    schema = {
        "type": "object",
        "properties": {"answer": {"type": "integer"}},
        "required": ["answer"],
        "additionalProperties": False,
    }
    backend = Kind().open(live, dict(os.environ))
    turn = Turn(MODEL, "Answer the sum.", (Message("user", "2 + 3"),), 256, schema)
    events = list(backend.turn(turn))
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert json.loads(text) == {"answer": 5}
    assert any(isinstance(e, Usage) and e.output_tokens > 0 for e in events)
    assert isinstance(events[-1], Stop)
