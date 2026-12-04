"""Batched job chunk embeddings and parallel gap questions (no model calls)."""

import threading
import time
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import openai
import pytest
import structlog

from app.clients import embedding_client
from app.schemas.gaps import GapQuestion
from app.services import experience_embedder, gap_analyzer

# ── Embeddings ───────────────────────────────────────────────────────────────


def test_several_texts_are_one_request_with_vectors_in_input_order(monkeypatch):
    client = MagicMock()
    client.embeddings.create.return_value = SimpleNamespace(
        data=[SimpleNamespace(index=1, embedding=[2.0]), SimpleNamespace(index=0, embedding=[1.0])],
        usage=SimpleNamespace(prompt_tokens=4, total_tokens=4),
    )
    monkeypatch.setattr(embedding_client, "get_embedding_client", lambda: client)
    monkeypatch.setattr("app.core.llm_call_logger.log_llm_call", lambda **k: None)

    assert embedding_client.embed_texts([" a ", "b"]) == [[1.0], [2.0]]
    client.embeddings.create.assert_called_once()
    assert client.embeddings.create.call_args.kwargs["input"] == ["a", "b"]
    assert embedding_client.embed_texts([]) == []
    with pytest.raises(ValueError):
        embedding_client.embed_texts(["a", "  "])


def _chunks(*contents):
    return [SimpleNamespace(id=uuid.uuid4(), content=c, embedding=None) for c in contents]


def _embed(chunks):
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = chunks
    experience_embedder.embed_job_chunks(uuid.uuid4(), db)
    return db


def test_job_chunks_are_embedded_in_batches(monkeypatch):
    sizes = []

    def fake(texts, embed_context):
        sizes.append(len(texts))
        return [[float(len(t))] for t in texts]

    monkeypatch.setattr(experience_embedder, "embed_texts", fake)
    chunks = _chunks(*["x" * (n + 1) for n in range(70)], "   ")

    db = _embed(chunks)

    assert sizes == [64, 6]
    assert chunks[0].embedding == [1.0] and chunks[69].embedding == [70.0]
    assert chunks[70].embedding is None  # nothing to embed
    db.commit.assert_called_once()


def test_a_failed_batch_falls_back_to_one_at_a_time(monkeypatch):
    def batch(texts, embed_context):
        raise RuntimeError("bad input somewhere")

    def one(text, embed_context):
        if text == "bad":
            raise RuntimeError("bad input")
        return [1.0]

    monkeypatch.setattr(experience_embedder, "embed_texts", batch)
    monkeypatch.setattr(experience_embedder, "embed_text", one)
    chunks = _chunks("good", "bad", "also good")

    _embed(chunks)

    assert [c.embedding for c in chunks] == [[1.0], None, [1.0]]


# ── Gap questions ────────────────────────────────────────────────────────────


def _requests(n):
    return [gap_analyzer._Request("gap", str(i), f"requirement {i}", "why") for i in range(n)]


def _question(mode, *, requirement, **kwargs):
    return GapQuestion(question_for_candidate=f"about {requirement}?", context="ctx")


def _rate_limit():
    response = httpx.Response(429, request=httpx.Request("POST", "https://example.invalid"))
    return openai.RateLimitError("slow down", response=response, body=None)


@pytest.mark.parametrize("limit", [1, 3])
def test_questions_run_a_few_at_a_time_and_keep_their_order(monkeypatch, limit):
    lock = threading.Lock()
    running, peak, seen = 0, 0, []

    def slow(mode, *, requirement, **kwargs):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        # Later requests finish first, to show the order comes from the requests.
        time.sleep(0.02 * (9 - int(requirement.split()[-1])) / 3)
        seen.append(structlog.contextvars.get_contextvars().get("tailoring_id"))
        with lock:
            running -= 1
        return _question(mode, requirement=requirement)

    monkeypatch.setattr(gap_analyzer, "_generate_question", slow)
    monkeypatch.setattr(gap_analyzer.settings, "gap_question_concurrency", limit)
    structlog.contextvars.bind_contextvars(tailoring_id="t-1")
    try:
        answered = gap_analyzer._ask_all(_requests(9), "profile", "job")
    finally:
        structlog.contextvars.clear_contextvars()

    assert [q.chunk_id for _, q in answered] == [str(i) for i in range(9)]
    assert peak == limit
    assert set(seen) == {"t-1"}  # call logs stay attributed to the tailoring


def test_a_rate_limited_question_is_asked_again_and_other_failures_drop_one(monkeypatch):
    attempts: dict[str, int] = {}

    def flaky(mode, *, requirement, **kwargs):
        attempts[requirement] = attempts.get(requirement, 0) + 1
        if requirement == "requirement 1" and attempts[requirement] == 1:
            raise _rate_limit()
        if requirement == "requirement 2":
            raise ValueError("unusable reply")
        return _question(mode, requirement=requirement)

    monkeypatch.setattr(gap_analyzer, "_generate_question", flaky)

    with patch.object(gap_analyzer.time, "sleep") as pause:
        answered = gap_analyzer._ask_all(_requests(4), "profile", "job")

    assert [q.chunk_id for _, q in answered] == ["0", "1", "3"]
    assert attempts["requirement 1"] == 2 and attempts["requirement 2"] == 1
    pause.assert_called_once_with(gap_analyzer._RATE_LIMIT_PAUSE_SECONDS)
