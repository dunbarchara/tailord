"""The pipelines probe's selection, spend cap, records and report (no model calls)."""

import json
import threading
from types import SimpleNamespace

import pytest

from app.core.llm_utils import LLMCallStats
from app.schemas.matching import SplitMatchResult
from evals.probes import pipelines as probe

PRICES = {
    probe.GENERATIVE_MODEL: {"input": 2.0, "cached": 0.0, "output": 10.0},
    probe.JEV_MODEL: {"input": 0.04, "cached": 0.0, "output": 0.0},
}


def _row(n, chunk_id=None):
    return {
        "id": f"p:{n}:prof",
        "chunk_id": chunk_id or f"p:{n}",
        "content": f"requirement {n}",
        "chunk_type": "bullet",
        "section": "Requirements",
        "candidate_header": "[CANDIDATE]\nName: Sam",
        "job_requirement": f"[BULLET] requirement {n}",
        "grouped_context": "ctx",
    }


def _claim(source="resume"):
    return SimpleNamespace(
        id=1,
        content="Built APIs",
        source_type=source,
        source_ref=None,
        claim_type="work_experience",
        group_id=None,
        group=None,
        group_key=None,
        date_range=None,
        keywords=None,
    )


def _item(n=1):
    return probe.Item(f"p:{n}:prof", _row(n), [_claim()])


# ── Selection ─────────────────────────────────────────────────────────────────


def test_sample_keeps_every_requirement_a_rule_acts_on():
    types = {}
    rows = []
    for n in range(500):
        rows.append(_row(n))
        types[f"p:{n}"] = "job_requirement" if n % 5 else "compensation"
    rule_ids = {r["id"] for r in rows if types[r["chunk_id"]] == "compensation"}

    picked = probe.select(rows, types, "sample")

    assert len(picked) == probe.SAMPLE_SIZE
    assert rule_ids <= {r["id"] for r in picked}
    assert picked == probe.select(rows, types, "sample")  # the same every time
    assert len(probe.select(rows, types, "full")) == 500
    assert len(probe.select(rows, types, "full", limit=7)) == 7


# ── Records ───────────────────────────────────────────────────────────────────


def test_a_transient_failure_is_not_a_finished_record(tmp_path):
    path = tmp_path / "run.jsonl"
    lines = [
        {"arm": "combined", "item_id": "a", "output": {}},
        {"arm": "split", "item_id": "a", "error": "JevRateLimitedError"},
        {"arm": "split", "item_id": "b", "error": "ValueError"},  # a measured outcome
    ]
    path.write_text("\n".join(json.dumps(r) for r in lines))

    assert set(probe.load_records(path)) == {("combined", "a"), ("split", "b")}


ROUTED = {
    "chunk_matching": "gpt-5.4",
    "requirement_classification": "jev-1.14.0",
    "requirement_writing": "gpt-5.4",
}


def test_each_arm_has_its_own_version(monkeypatch):
    base = probe.versions_of(ROUTED)
    assert base == probe.versions_of(dict(ROUTED)) and base["combined"] != base["split"]

    # A different writer changes the split arm only.
    other_writer = probe.versions_of({**ROUTED, "requirement_writing": "x"})
    assert other_writer["split"] != base["split"] and other_writer["combined"] == base["combined"]

    # So does the confidence rule, which the combined arm never uses.
    monkeypatch.setattr(probe, "STRONG_MIN_PROBABILITY", 0.5)
    assert probe.versions_of(ROUTED)["split"] != base["split"]
    assert probe.versions_of(ROUTED)["combined"] == base["combined"]

    # A different combined model changes that arm only.
    other_model = probe.versions_of({**ROUTED, "chunk_matching": "y"})
    assert other_model["combined"] != base["combined"]


def test_records_are_read_from_each_arms_own_file(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "OUT_DIR", tmp_path)
    for arm, version in (("combined", "c1"), ("split", "s1"), ("split", "s2")):
        path = probe.results_path(arm, version)
        path.write_text(json.dumps({"arm": arm, "item_id": version, "output": {}}) + "\n")

    records = probe.load_arms({"combined": "c1", "split": "s2"})

    assert set(records) == {("combined", "c1"), ("split", "s2")}  # not the older split results


def test_a_run_records_the_result_flags_and_usage(monkeypatch):
    def fake(claims, *, pipeline, stats, **kwargs):
        stats.classification.append(LLMCallStats(2000, 10, 0, 90, None))
        stats.writing.append(LLMCallStats(1000, 100, 0, 800, None))
        return SplitMatchResult(
            score=1,
            rationale="r",
            advocacy_blurb="b",
            experience_sources=["resume"],
            semantic_type="company_description",
            sets_type=True,
            sets_flags=True,
            should_render=True,
            include_in_scoring=True,
            classification={"pipeline": "split", "answers": {}},
        )

    monkeypatch.setattr(probe, "score_with_claims", fake)

    record = probe.run_one("split", _item(), PRICES, "v1")

    assert record["output"]["include_in_scoring"] is True  # the split rule, not the combined one
    assert record["output"]["semantic_type"] == "company_description"
    assert record["calls"] == {"classification": 1, "writing": 1, "combined": 0}
    assert (record["jev_ms"], record["write_ms"]) == (90, 800)
    # 2000 Jev tokens at $0.04/M, 1000 in and 100 out at $2/M and $10/M
    assert record["cost_usd"] == pytest.approx(0.00008 + 0.002 + 0.001)
    assert record["available_sources"] == ["resume"]


def test_a_failed_requirement_is_recorded_with_what_it_cost(monkeypatch):
    def fake(claims, *, stats, **kwargs):
        stats.combined.append(LLMCallStats(1000, 50, 0, 500, None))
        raise ValueError("advocacy_blurb is empty")

    monkeypatch.setattr(probe, "score_with_claims", fake)

    record = probe.run_one("combined", _item(), PRICES, "v1")

    assert record["error"] == "ValueError" and "output" not in record
    assert record["cost_usd"] == pytest.approx(0.002 + 0.0005)


# ── The cap ───────────────────────────────────────────────────────────────────


def _units(n, estimate):
    return [("split", _item(i), estimate) for i in range(n)]


def test_the_cap_stops_new_work_but_lets_started_work_finish():
    saved = []

    def call(arm, item):
        return {"item_id": item.id, "cost_usd": 1.0}

    outcome = probe.execute(_units(10, 1.0), call, saved.append, max_spend=3.5, concurrency=1)

    assert len(saved) == 3 and outcome["stopped_at_cap"]
    assert outcome["spent"] == pytest.approx(3.0)


def test_calls_in_flight_count_against_the_cap():
    gate = threading.Event()
    started = []

    def call(arm, item):
        started.append(item.id)
        gate.wait(1)
        return {"item_id": item.id, "cost_usd": 1.0}

    # Four could run at once, but only two fit under $2.50 at $1.00 each.
    timer = threading.Timer(0.3, gate.set)
    timer.start()
    outcome = probe.execute(_units(4, 1.0), call, lambda r: None, max_spend=2.5, concurrency=4)
    timer.cancel()

    assert len(started) == 2 and outcome["stopped_at_cap"]


def test_everything_runs_when_the_cap_allows_it():
    saved = []
    outcome = probe.execute(
        _units(5, 0.5),
        lambda arm, item: {"item_id": item.id, "cost_usd": 0.4},
        saved.append,
        max_spend=10,
        concurrency=3,
    )
    assert len(saved) == 5 and not outcome["stopped_at_cap"]


# ── Estimates ─────────────────────────────────────────────────────────────────


def test_a_writing_call_adds_to_the_split_estimate_and_measured_tokens_replace_guesses():
    item = _item()
    out = probe.OUTPUT_TOKENS
    with_text = probe.estimate_unit("split", item, PRICES, out, writes=True)
    without = probe.estimate_unit("split", item, PRICES, out, writes=False)
    assert with_text > without > 0

    measured = probe.measured_output_tokens(
        [
            {"arm": "combined", "tokens_out": {"combined": 300}},
            {"arm": "combined", "tokens_out": {"combined": 100}},
            {"arm": "split", "tokens_out": {"writing": 90}},
            {"arm": "split", "error": "ValueError", "tokens_out": {"writing": 9999}},
        ]
    )
    assert measured == {"combined": 200, "writing": 90}
    assert probe.measured_output_tokens([]) == probe.OUTPUT_TOKENS


# ── The report ────────────────────────────────────────────────────────────────


def _record(arm, item, score, semantic_type="job_requirement", sources=("resume",), **extra):
    include, render = (True, True)
    return {
        "arm": arm,
        "item_id": item,
        "output": {
            "score": score,
            "semantic_type": semantic_type,
            "include_in_scoring": include,
            "should_render": render,
            "rationale": "r",
            "advocacy_blurb": "b" if score in (1, 2) else None,
            "experience_sources": list(sources) if score in (1, 2) else [],
        },
        "available_sources": ["resume"],
        "cost_usd": 0.01,
        "latency_ms": 1000,
        "jev_ms": 90,
        "write_ms": 800,
        "calls": {"writing": 1 if score != -1 else 0},
        "classification": {
            "answers": {
                "match_score": {"choice": str(score)},
                "semantic_type": {"choice": semantic_type},
            }
        },
        **extra,
    }


def test_the_report_counts_what_the_criteria_ask_about():
    records = {}
    for arm, scores in (("combined", (2, 0, 2)), ("split", (2, 1, -1))):
        for item, score in zip("abc", scores):
            records[(arm, item)] = _record(arm, item, score)
    # Item c is a pay line that the combined arm scored and the split arm did not.
    records[("combined", "c")]["output"]["semantic_type"] = "compensation"
    records[("split", "c")]["output"]["semantic_type"] = "compensation"
    records[("combined", "b")]["output"]["experience_sources"] = ["github"]  # not in the context
    records[("split", "a")] = {
        "arm": "split",
        "item_id": "a",
        "error": "ValueError",
        "cost_usd": 0.02,
        "latency_ms": 5,
    }
    truth = {
        "a": {"score": "2", "type": "job_requirement"},
        "b": {"score": "1", "type": "job_requirement"},
        "c": {"score": "-1", "type": "compensation"},
    }

    text = probe.summarize(
        records, truth, {"a": "2", "b": "0", "c": "-1"}, {"a": "job_requirement"}
    )

    assert "Items finished by both arms: 3 (compared on score: 2)" in text
    assert "| split | 1/3 (33%) | {'ValueError': 1} |" in text
    # Against the labels: combined is right on a only (b should be 1, c should not be scored);
    # split's one failure is left out and its other two are right.
    assert "| combined | 1/3 (33%) | 3/3 (100%) |" in text
    assert "| split | 2/2 (100%) | 2/2 (100%) |" in text
    # Pay line c: combined scored it, split did not.
    assert "| combined | 1 | 1 | 0 | 1 |" in text
    assert "| split | 1 | 0 | 0 | 0 |" in text
    # Combined's item b cites a source that is not in its context, and has text on a gap.
    assert "| combined | 1 | 0 | 0 | 1 |" in text
    assert "| split | 0 | 0 | 0 | 0 |" in text


def test_the_report_says_when_nothing_has_finished():
    assert "No item" in probe.summarize({}, {}, {}, {})
