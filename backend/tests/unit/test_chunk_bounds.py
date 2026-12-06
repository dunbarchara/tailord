"""Chunk-based job bounds (no model calls)."""

from types import SimpleNamespace

import pytest

from app.config import Settings
from app.prompts import requirement_writing
from app.services import job_bounds_detector as detector
from app.services.chunk_display import is_display_ready
from app.services.chunk_extractor import extract_chunks
from app.services.job_bounds_detector import ChunkBounds, split_chunks
from evals.probes import job_bounds as probe

PAGE = """[Logo](https://example.com) back to all of the open jobs

## Location

San Francisco and also New York

Intro paragraph about the team and its work.

## Requirements

- Five years of Python
  across two products
- Comfort with Postgres

## A note on tools

People who thrive here are curious about tools.
They use them to think better.

## Equal opportunity

We are an equal opportunity employer.
"""


def _numbers(chunks, *starts):
    """1-based chunk numbers whose content starts with each of `starts`."""
    return [next(n for n, c in enumerate(chunks, 1) if c.content.startswith(s)) for s in starts]


def test_every_chunk_knows_its_lines():
    chunks = extract_chunks(PAGE)
    lines = PAGE.splitlines()

    for chunk in chunks:
        assert 1 <= chunk.first_line <= chunk.last_line <= len(lines)
        assert lines[chunk.first_line - 1].strip() and lines[chunk.last_line - 1].strip()
    [bullet, note] = _numbers(chunks, "Five years", "People who thrive")
    assert chunks[bullet - 1].last_line == chunks[bullet - 1].first_line + 1  # continuation
    assert chunks[note - 1].last_line == chunks[note - 1].first_line + 1  # two-line paragraph


def test_a_split_never_cuts_a_paragraph_and_keeps_sections_within_their_part():
    chunks = extract_chunks(PAGE)
    first, last = _numbers(chunks, "Intro paragraph", "People who thrive")

    pre, core, post = split_chunks(chunks, ChunkBounds(first_chunk=first, last_chunk=last))

    assert [c.content for c in pre][-2:] == ["Location", "San Francisco and also New York"]
    assert core[-1].content.endswith("They use them to think better.")
    assert [c.content for c in post][0] == "Equal opportunity"
    # The page heading before the posting is not the section of the posting's first lines.
    assert core[0].section is None
    assert next(c for c in core if c.content.startswith("Five")).section == "Requirements"


@pytest.mark.parametrize(
    "bounds",
    [
        ChunkBounds(),
        ChunkBounds(first_chunk=99, last_chunk=0),
        ChunkBounds(first_chunk=4, last_chunk=2),
    ],
)
def test_missing_or_impossible_bounds_keep_the_whole_page(bounds):
    chunks = extract_chunks(PAGE)
    pre, core, post = split_chunks(chunks, bounds)
    assert (pre, len(core), post) == ([], len(chunks), [])


def test_a_number_outside_the_page_is_sent_back_to_the_model():
    check = detector._check_range(5)
    check(ChunkBounds(first_chunk=1, last_chunk=5))
    for bad in (ChunkBounds(first_chunk=6), ChunkBounds(first_chunk=3, last_chunk=2)):
        with pytest.raises(ValueError):
            check(bad)


def test_chunk_mode_is_the_default():
    assert Settings.model_fields["job_bounds_mode"].default == "chunks"


def test_the_mode_setting_picks_the_detector(monkeypatch):
    monkeypatch.setattr(detector, "detect_chunk_bounds", lambda md: "chunks")
    monkeypatch.setattr(detector, "detect_job_content_bounds", lambda md: "anchors")
    for mode in ("chunks", "anchors"):
        monkeypatch.setattr(detector.settings, "job_bounds_mode", mode)
        assert detector.detect_bounds("page") == mode


def test_a_failed_call_keeps_the_whole_page(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(
        detector, "resolve_llm", lambda task: SimpleNamespace(client=None, model="m")
    )
    monkeypatch.setattr(detector, "llm_parse_with_retry", boom)
    assert detector.detect_chunk_bounds(PAGE) == ChunkBounds()


def test_the_probe_scores_chunk_answers_on_lines():
    chunks = extract_chunks(PAGE)
    first, last = _numbers(chunks, "Intro paragraph", "People who thrive")
    kept = probe.kept_lines("chunks:gpt-5.4", PAGE, {"first_chunk": first, "last_chunk": last})
    lines = PAGE.splitlines()
    assert lines[min(kept) - 1].startswith("Intro paragraph")
    assert lines[max(kept) - 1] == "They use them to think better."
    assert probe.kept_lines("jev-chunk-edges", PAGE, {"first": first, "last": last}) == kept
    _, questions = probe.jev_request("jev-chunk-edges", PAGE)
    assert list(questions["first"]["criteria"]) == [str(n) for n in range(1, len(chunks) + 1)]


def test_the_writer_is_told_to_keep_gaps_out_of_the_blurb():
    assert "Never mention what is missing" in requirement_writing.SYSTEM
    assert "Say how that evidence bears on this requirement" in requirement_writing.SYSTEM
    # No stock phrase to copy, and no rule about how a blurb opens: both made them formulaic.
    assert "foundation" not in requirement_writing.SYSTEM.lower()
    assert "opening" not in requirement_writing.SYSTEM.lower()


@pytest.mark.parametrize(
    "content,shown",
    [
        ("[![Acme](https://example.com/logo.png)](https://example.com/)", False),
        ("[![Acme]()](https://example.com/)", False),
        ("![Acme]()", False),
        ("[Back to jobs](https://example.com/jobs)", False),
        ("Read [our handbook](https://example.com/handbook) before applying.", True),
    ],
)
def test_a_logo_or_bare_link_is_not_shown(content, shown):
    chunk = SimpleNamespace(chunk_type="bullet", content=content, section=None)
    assert is_display_ready(chunk) is shown
