import pytest

from evals import metrics
from evals.tasks.base import EvalItem
from evals.tasks.match_score import MATCH_SCORE, load_items, normalize


def _item(intro: bool) -> EvalItem:
    return EvalItem(id="x", input={"intro": intro}, labels={})


def test_intro_gap_counts_as_not_scored():
    assert normalize(_item(True), "0") == "-1"
    assert normalize(_item(True), "1") == "1"
    assert normalize(_item(False), "0") == "0"


def test_ordinal_quality_gives_half_credit_one_level_off():
    pairs = [("2", "2"), ("2", "1"), ("2", "0"), ("-1", "0"), ("-1", "-1"), ("1", None)]
    result = metrics.ordinal_quality(pairs, MATCH_SCORE.ordinal)
    assert result["partial_credit"] == pytest.approx(2.5 / 6)
    assert result["on_off_scale_agreement"] == pytest.approx(4 / 6)
    assert result["n_both_on_scale"] == 3


def test_weighted_kappa_is_one_for_perfect_agreement():
    pairs = [("0", "0"), ("1", "1"), ("2", "2")]
    assert metrics.ordinal_quality(pairs, MATCH_SCORE.ordinal)["weighted_kappa"] == 1.0


def test_loaded_items_are_fully_labeled_and_never_mark_an_intro_as_a_gap():
    items = load_items()
    assert items
    for item in items:
        assert item.labels["adjudicated"] in MATCH_SCORE.labels
        if item.input["intro"]:
            assert "0" not in item.labels.values()
