"""The `split` pipeline's code rules, row by row."""

import pytest

from app.prompts.requirement_classification import SEMANTIC_TYPES
from app.services.requirement_rules import (
    LEAD_IN_MAX_WORDS,
    SEMANTIC_TYPE_RULES,
    STRONG_MIN_PROBABILITY,
    FirstScoring,
    apply_confidence_bias,
    apply_first_scoring_rules,
    apply_rescore_rules,
    is_lead_in,
    not_scored_explanation,
)

SCORES = (-1, 0, 1, 2)


@pytest.mark.parametrize("show", [True, False])
@pytest.mark.parametrize("score", SCORES)
@pytest.mark.parametrize(
    "semantic_type,render",
    [("compensation", True), ("location", False), ("application_info", False), ("legal", False)],
)
def test_types_with_nothing_to_score_are_never_scored(semantic_type, render, score, show):
    assert apply_first_scoring_rules(score, semantic_type, show) == FirstScoring(-1, False, render)


@pytest.mark.parametrize("show", [True, False])
@pytest.mark.parametrize(
    "score,stored,included",
    [(2, 2, True), (1, 1, True), (0, -1, False), (-1, -1, False)],
)
def test_company_description_is_never_a_gap(score, stored, included, show):
    result = apply_first_scoring_rules(score, "company_description", show)
    assert result == FirstScoring(stored, included, True)


@pytest.mark.parametrize("show", [True, False])
@pytest.mark.parametrize("score", SCORES)
@pytest.mark.parametrize("semantic_type", ["job_requirement", "role_description"])
def test_candidate_facing_types_keep_jevs_score_and_always_count(semantic_type, score, show):
    assert apply_first_scoring_rules(score, semantic_type, show) == FirstScoring(score, True, True)


@pytest.mark.parametrize("show", [True, False])
@pytest.mark.parametrize("score", SCORES)
def test_other_follows_the_show_answer_and_counts_when_scored(score, show):
    assert apply_first_scoring_rules(score, "other", show) == FirstScoring(score, score != -1, show)


def test_every_semantic_type_jev_can_pick_has_a_rule_and_an_explanation():
    assert set(SEMANTIC_TYPES) == set(SEMANTIC_TYPE_RULES)
    for semantic_type in [*SEMANTIC_TYPES, None]:
        explanation = not_scored_explanation(semantic_type)
        assert explanation.startswith("Not scored: ")
        # A rationale containing this word marks the item as a failed evaluation.
        assert "error" not in explanation.lower()


@pytest.mark.parametrize(
    "score,probabilities,expected",
    [
        (2, {"2": 0.97, "1": 0.03}, 2),
        (2, {"2": STRONG_MIN_PROBABILITY}, 2),  # at the threshold counts as sure
        (2, {"2": STRONG_MIN_PROBABILITY - 0.01, "1": 0.3}, 1),
        (2, {"2": 0.5, "1": 0.5}, 1),
        (2, {}, 2),  # no probabilities reported: the score stands
        (1, {"1": 0.4, "0": 0.5}, 1),  # no partial/gap rule while it is switched off
        (0, {"0": 0.4}, 0),
        (-1, {"-1": 0.3}, -1),
    ],
)
def test_a_strong_answer_needs_enough_probability_and_nothing_else_moves(
    score, probabilities, expected
):
    assert apply_confidence_bias(score, probabilities) == expected


def test_partial_to_gap_rule_works_when_a_number_is_set(monkeypatch):
    monkeypatch.setattr("app.services.requirement_rules.PARTIAL_MAX_GAP_PROBABILITY", 0.4)
    assert apply_confidence_bias(1, {"1": 0.5, "0": 0.4}) == 0
    assert apply_confidence_bias(1, {"1": 0.6, "0": 0.39}) == 1
    assert apply_confidence_bias(2, {"2": 0.9, "0": 0.5}) == 2  # only partial answers move down


@pytest.mark.parametrize(
    "content,expected",
    [
        ("Minimum Qualifications:", True),
        ("Additional or Preferred Qualifications:", True),
        ("We're looking for someone who has:", True),
        ("  **Who you are:**  ", True),  # closing markup after the colon
        ("**Who you are**:", True),
        ("Experience with one or more of the following:", True),
        ("Experience with Python.", False),
        ("Ratio of 3:1 between reviewers and authors", False),  # a colon, but not the end
        ("Qualifications", False),  # a plain label has no colon: left to Jev
        ("", False),
        (" ".join(["word"] * LEAD_IN_MAX_WORDS) + ":", True),
        (" ".join(["word"] * (LEAD_IN_MAX_WORDS + 1)) + ":", False),  # a sentence with content
    ],
)
def test_a_short_line_ending_in_a_colon_is_a_lead_in(content, expected):
    assert is_lead_in(content) is expected


@pytest.mark.parametrize("score", SCORES)
@pytest.mark.parametrize("semantic_type", [*SEMANTIC_TYPES])
@pytest.mark.parametrize("show", [True, False])
def test_a_lead_in_is_never_scored_or_counted_and_shows_as_its_type_does(
    semantic_type, score, show
):
    result = apply_first_scoring_rules(score, semantic_type, show, lead_in=True)
    expected_render = SEMANTIC_TYPE_RULES[semantic_type][1]
    assert (result.score, result.include_in_scoring) == (-1, False)
    assert result.should_render == (show if expected_render is None else expected_render)


@pytest.mark.parametrize(
    "chunk_type,score,stored,included",
    [
        ("paragraph", 0, -1, False),  # an introduction of the role is never a gap
        ("paragraph", -1, -1, False),  # and Jev's own "not scored" is not counted
        ("paragraph", 1, 1, True),
        ("paragraph", 2, 2, True),
        ("bullet", 0, 0, True),  # a bullet describing the role can still be a gap
        ("bullet", -1, -1, True),
        ("bullet", 2, 2, True),
    ],
)
def test_role_description_paragraphs_are_never_gaps_but_bullets_can_be(
    chunk_type, score, stored, included
):
    result = apply_first_scoring_rules(score, "role_description", True, chunk_type=chunk_type)
    assert result == FirstScoring(stored, included, True)


@pytest.mark.parametrize("score", SCORES)
@pytest.mark.parametrize("semantic_type", [*SEMANTIC_TYPES, None])
@pytest.mark.parametrize("chunk_type", ["paragraph", "bullet"])
def test_a_rescore_keeps_lead_ins_and_introductions_out_of_gaps(chunk_type, semantic_type, score):
    never_gap = semantic_type == "company_description" or (
        semantic_type == "role_description" and chunk_type == "paragraph"
    )
    expected = -1 if never_gap and score == 0 else score
    assert apply_rescore_rules(score, semantic_type, chunk_type=chunk_type) == expected
    assert apply_rescore_rules(score, semantic_type, chunk_type=chunk_type, lead_in=True) == -1
