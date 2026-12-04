"""Which scoring pipeline a tailoring uses, and what it records about its cost."""

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.clients.llm_registry import active_scoring_pipeline
from app.config import Settings
from app.services.chunk_matcher import _build_candidate_header, _pipeline_for_job
from app.services.profile_formatter import NO_PRONOUNS_LINE, format_sourced_profile
from app.services.usage_summary import summarize_usage


def test_split_is_the_default():
    assert Settings.model_fields["scoring_pipeline"].default == "split"


def _db_with_choice(chosen):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = (chosen,)
    return db


@pytest.mark.parametrize("setting", ["combined", "split"])
@pytest.mark.parametrize("chosen", ["combined", "split", None])
def test_a_tailorings_own_choice_beats_the_setting(monkeypatch, setting, chosen):
    monkeypatch.setattr("app.config.settings.scoring_pipeline", setting)
    monkeypatch.setattr("app.config.settings.matching_mode", "vector")

    assert _pipeline_for_job(_db_with_choice(chosen), uuid.uuid4()) == (chosen or setting)
    assert active_scoring_pipeline(chosen) == (chosen or setting)


def test_llm_matching_mode_is_always_combined(monkeypatch):
    monkeypatch.setattr("app.config.settings.matching_mode", "llm")
    assert active_scoring_pipeline("split") == "combined"


@pytest.mark.parametrize("pronouns", [None, ""])
def test_missing_pronouns_are_stated_not_left_to_be_guessed(pronouns):
    assert NO_PRONOUNS_LINE in _build_candidate_header("Alex Chen", pronouns)
    assert NO_PRONOUNS_LINE in format_sourced_profile(
        {}, candidate_name="Alex Chen", pronouns=pronouns
    )


def test_saved_pronouns_are_used_as_given():
    header = _build_candidate_header("Alex Chen", "she/her")
    assert "she/her" in header and NO_PRONOUNS_LINE not in header


def test_usage_separates_the_cost_of_creation_from_later_work():
    created = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def call(name, model, when, tokens_in=1_000_000, tokens_out=0):
        return SimpleNamespace(
            prompt_name=name,
            model=model,
            input_tokens=tokens_in,
            cached_tokens=0,
            output_tokens=tokens_out,
            latency_ms=100,
            created_at=when,
        )

    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [
        call("requirement_writing", "gpt-5.4", created - timedelta(seconds=5)),
        call("requirement_writing", "gpt-5.4", created + timedelta(minutes=5)),
        call("other", "a-model-with-no-price", created),
    ]

    usage = summarize_usage(db, uuid.uuid4(), created)

    assert usage["creation_cost_usd"] == pytest.approx(2.50)
    assert usage["total_cost_usd"] == pytest.approx(5.00)
    assert usage["has_unpriced_calls"] is True
    writing = next(r for r in usage["rows"] if r["prompt_name"] == "requirement_writing")
    assert (writing["calls"], writing["latency_ms"]) == (2, 200)
