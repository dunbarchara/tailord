"""Reasoning effort and temperature set per registry entry."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.clients import llm_client
from app.clients.llm_registry import DEV_REGISTRY_PATH, ModelSpec, load_registry
from app.core.llm_utils import _reasoning_tokens


def _spec(**settings):
    return ModelSpec(name="n", provider="p", adapter="openai_compat", model="m", **settings)


def test_an_entry_with_no_settings_uses_the_plain_client():
    client = MagicMock()
    assert llm_client._with_request_settings(client, _spec()) is client


@pytest.mark.parametrize(
    "settings,expected",
    [
        ({"reasoning_effort": "high", "temperature": False}, {"reasoning_effort": "high"}),
        ({"reasoning_effort": "none"}, {"reasoning_effort": "none", "temperature": 0.1}),
        ({"temperature": False}, {}),
    ],
)
def test_the_settings_reach_both_request_methods(settings, expected):
    client = MagicMock()
    wrapped = llm_client._with_request_settings(client, _spec(**settings))

    wrapped.chat.completions.create(model="m", messages=[], temperature=0.1)
    wrapped.beta.chat.completions.parse(model="m", messages=[], temperature=0.1)

    for call in (client.chat.completions.create, client.beta.chat.completions.parse):
        assert call.call_args.kwargs == {"model": "m", "messages": [], **expected}


def test_the_benchmark_entries_are_local_and_consistent():
    registry = load_registry(DEV_REGISTRY_PATH)
    entries = {n: s for n, s in registry.models.items() if n.startswith("gpt-6")}
    assert len(entries) == 11
    for name, spec in entries.items():
        assert name == f"{spec.model}-{spec.reasoning_effort}"
        assert spec.temperature == (spec.reasoning_effort == "none")
        assert spec.pricing is not None


def test_reasoning_tokens_are_read_when_reported():
    details = SimpleNamespace(reasoning_tokens=40)
    assert _reasoning_tokens(SimpleNamespace(completion_tokens_details=details)) == 40
    assert _reasoning_tokens(SimpleNamespace(completion_tokens_details=None)) == 0
    assert _reasoning_tokens(MagicMock()) == 0
