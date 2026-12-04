"""The model comparison harness: routing, recording, checks and report (no model calls)."""

import json
from types import SimpleNamespace

import pytest

from app.services import requirement_writer
from evals.probes import model_comparison as probe


def _client(*replies):
    """A chat client that returns `replies` in turn and records what it was sent."""
    sent = []

    def create(**kwargs):
        sent.append(kwargs)
        content = replies[min(len(sent), len(replies)) - 1]
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")
            ],
            usage=SimpleNamespace(
                prompt_tokens=1000,
                completion_tokens=100,
                total_tokens=1100,
                prompt_tokens_details=None,
                completion_tokens_details=SimpleNamespace(reasoning_tokens=30),
            ),
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return client, sent


def _case():
    return probe.Case(
        "writing",
        "case-1",
        {
            "candidate_header": "[CANDIDATE]\nName: Alex",
            "job_requirement": "[BULLET] Python",
            "labeled_context": "• Built APIs  [resume]",
            "semantic_type": "job_requirement",
            "score": 1,
            "available_sources": ["resume"],
        },
    )


def _reply(**over):
    base = {
        "rationale": "r",
        "advocacy_blurb": "Alex built APIs.",
        "experience_sources": ["resume"],
    }
    return json.dumps(base | over)


@pytest.fixture
def routed(monkeypatch):
    def setup(*replies):
        client, sent = _client(*replies)
        monkeypatch.setattr(
            probe, "resolve_model", lambda name: SimpleNamespace(client=client, model="gpt-5.4")
        )
        return sent

    return setup


def test_the_apps_own_function_runs_against_the_setup_and_retries_are_counted(routed):
    sent = routed(_reply(experience_sources=["Beta Technologies"]), _reply())
    original = requirement_writer.resolve_llm

    with probe.routed_to_current():
        record = probe.run_one("some-setup", _case())

    assert record["output"]["advocacy_blurb"] == "Alex built APIs."
    assert len(sent) == 2 and len(record["requests"]) == 2  # a refused source, then a retry
    assert record["requests"][0]["reasoning"] == 30
    assert record["cost_usd"] == pytest.approx(2 * (1000 * 2.5 + 100 * 15) / 1e6)
    assert requirement_writer.resolve_llm is original  # restored afterwards


def test_a_case_that_never_validates_is_a_recorded_failure(routed):
    routed("not json")

    with probe.routed_to_current():
        record = probe.run_one("some-setup", _case())

    assert record["error"] == "ValidationError" and record["cost_usd"] > 0


def test_writing_checks_catch_gap_mentions_and_gendered_words():
    found = probe.checks(
        _case(), {"advocacy_blurb": "He built APIs, though his profile does not show scale."}
    )
    assert found["blurb_names_a_gap"] and found["gendered"]
    clean = probe.checks(_case(), {"advocacy_blurb": "Alex built APIs used by three teams."})
    assert not clean["blurb_names_a_gap"] and not clean["gendered"]


def test_a_changed_input_is_run_again():
    a, b = _case(), _case()
    assert a.key() == b.key()
    b.inputs["score"] = 2
    assert a.key() != b.key()


def test_the_report_lists_every_setup_with_its_failures():
    def record(entry, **extra):
        return {
            "entry": entry,
            "task": "writing",
            "case": "c",
            "key": "k",
            "ms": 2000,
            "cost_usd": 0.001,
            "requests": [{"reasoning": 10}],
            **extra,
        }

    ok = {
        "blurb_names_a_gap": True,
        "gendered": False,
        "has_blurb": True,
        "foundation": False,
        "chars": 90,
    }
    text = probe.summarize(
        [record("a", checks=ok), record("b", error="ValidationError", detail="bad source")],
        ["a", "b"],
    )

    assert "| a | 0/1 | 0 | 1/1 |" in text
    assert "| b | 1/1 | 0 | 0/0 |" in text
    assert "bad source" in text
