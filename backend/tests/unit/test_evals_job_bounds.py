"""The job_bounds probe's line handling and scoring (no model calls)."""

from types import SimpleNamespace

import pytest

from app.services.job_bounds_detector import JobContentBounds
from evals.probes import job_bounds as probe

PAGE = (
    "Home\n\nAbout the role\nBuild and run services.\n\nApply now\nEqual opportunity employer text."
)


def test_anchor_lines_follow_production_bounds():
    bounds = JobContentBounds(start_anchor="About the role", end_anchor="Build and run services.")
    assert probe.anchor_lines(PAGE, bounds) == {3, 4}


def test_missing_anchors_keep_every_non_blank_line():
    everything = set(probe.content_lines(PAGE))
    assert probe.anchor_lines(PAGE, JobContentBounds()) == everything
    unmatched = JobContentBounds(start_anchor="not on the page")
    assert probe.anchor_lines(PAGE, unmatched) == everything


def test_best_span_bridges_one_doubtful_line_and_drops_the_rest():
    probabilities = {1: 0.1, 3: 0.9, 4: 0.4, 6: 0.95, 7: 0.05, 8: 0.6}
    assert probe.best_span(probabilities) == {3, 4, 6}
    assert probe.best_span({1: 0.2, 2: 0.3}) == set()


def test_score_separates_lost_content_from_kept_junk():
    scores = probe.score(kept={4, 6}, truth={3, 4})
    assert (scores["lost"], scores["junk"]) == (1, 1)
    assert not scores["exact"] and not scores["exact_start"] and not scores["exact_end"]
    assert probe.score({3, 4}, {3, 4})["iou"] == 1.0


def test_jev_requests_ask_per_line_or_per_edge():
    _, per_line = probe.jev_request("jev-lines", PAGE)
    assert list(per_line) == [f"line_{n}" for n in probe.content_lines(PAGE)]
    _, edges = probe.jev_request("jev-edges", PAGE)
    assert list(edges) == ["first", "last"]
    assert list(edges["first"]["criteria"]) == [str(n) for n in probe.content_lines(PAGE)]


class _FakeJev:
    """Answers each question with "keep" probability 0.9, or the first / last option."""

    def system_one(self, model, state, questions):
        answers = {}
        for name, question in questions.items():
            options = list(question["criteria"])
            answers[name] = SimpleNamespace(
                choice=options[-1] if name == "last" else options[0],
                probabilities={"keep": 0.9, "drop": 0.1},
            )
        usage = SimpleNamespace(input_tokens=1000, output_tokens=10)
        return SimpleNamespace(answers=answers, usage=usage)


@pytest.mark.parametrize("arm", probe.JEV_ARMS)
def test_jev_answers_become_kept_lines(arm, monkeypatch):
    resolved = SimpleNamespace(client=_FakeJev(), model=probe.SCORER)
    monkeypatch.setattr(probe, "resolve_model", lambda name: resolved)
    monkeypatch.setattr(probe, "price_for", lambda name: {"input": 1.0, "output": 0.0})
    result = probe.call(arm, PAGE)
    assert result["cost_usd"] == pytest.approx(0.001)
    assert probe.kept_lines(arm, PAGE, result["output"]) == set(probe.content_lines(PAGE))
