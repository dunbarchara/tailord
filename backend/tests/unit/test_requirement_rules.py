"""The `split` pipeline's code rules, row by row."""

import pytest

from app.prompts.requirement_classification import SEMANTIC_TYPES
from app.services.requirement_rules import (
    SEMANTIC_TYPE_RULES,
    FirstScoring,
    apply_first_scoring_rules,
    apply_rescore_rules,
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


@pytest.mark.parametrize("score", SCORES)
@pytest.mark.parametrize("semantic_type", [*SEMANTIC_TYPES, None])
def test_a_rescore_only_stops_company_introductions_becoming_gaps(semantic_type, score):
    expected = -1 if semantic_type == "company_description" and score == 0 else score
    assert apply_rescore_rules(score, semantic_type) == expected
