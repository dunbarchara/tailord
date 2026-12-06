"""The `split` scoring pipeline through all four scoring paths, with a fake Jev and writer.

Everything between the two model calls and the saved chunk is real: question building, the
rules, the writer's checks and retries, and how each path saves the result.
"""

import json
import time
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import openai
import pytest

from app.clients.jev_client import JevConnectionError, JevResponseError
from app.core.llm_tasks import TaskName
from app.schemas.matching import RequirementWriting
from app.services.chunk_matcher import (
    _build_grouped_context,
    enrich_job_chunks,
    re_enrich_single_chunk,
    refresh_job_chunks,
)
from app.services.job_bounds_detector import JobContentBounds
from app.services.requirement_scorer import score_requirement_split

PENDING = {"pipeline": "split", "pending_first_scoring": True}

GOOD_WRITING = RequirementWriting(
    rationale="The resume shows it.", advocacy_blurb="Sam built it.", experience_sources=["resume"]
)
GAP_WRITING = RequirementWriting(rationale="No evidence of it was found.")


class FakeJev:
    """Answers each question from `choices`, recording what it was asked."""

    def __init__(self, choices=None, error=None, delay=0):
        self.choices = {"match_score": "2", "semantic_type": "job_requirement", "show": "show"}
        self.choices.update(choices or {})
        self.per_requirement: dict[str, dict] = {}  # requirement text -> its own choices
        self.probabilities: dict[str, dict] = {}  # question -> {option: probability}
        self.error = error
        self.delay = delay
        self.calls: list[SimpleNamespace] = []

    def system_one(self, model, state, questions):
        self.calls.append(SimpleNamespace(model=model, state=state, questions=questions))
        time.sleep(self.delay)
        if self.error:
            raise self.error
        choices = dict(self.choices)
        for requirement, own in self.per_requirement.items():
            if requirement in state:
                choices |= own
        answers = {
            name: SimpleNamespace(
                choice=choices[name],
                model_dump=lambda exclude, name=name: (
                    {"choice": choices[name]}
                    | (
                        {"probabilities": self.probabilities[name]}
                        if name in self.probabilities
                        else {}
                    )
                ),
            )
            for name in questions
        }
        return SimpleNamespace(
            model="jev-test",
            answers=answers,
            usage=SimpleNamespace(input_tokens=100, output_tokens=5),
            latency_ms=7,
            attempts=1,
        )


class FakeWriter:
    """Stands in for llm_parse, so llm_parse_with_retry and the validator stay real."""

    def __init__(self, *replies):
        self.replies = list(replies) or [GOOD_WRITING]
        self.automatic = not replies  # then a gap gets a gap's text, anything else a match's
        self.prompts: list[str] = []

    def __call__(self, client, model, messages, response_model, *args, **kwargs):
        assert response_model is RequirementWriting
        self.prompts.append(messages[1]["content"])
        reply = self.replies[min(len(self.prompts), len(self.replies)) - 1]
        if self.automatic and "Score: gap" in messages[1]["content"]:
            reply = GAP_WRITING
        if isinstance(reply, Exception):
            raise reply
        return reply


def _claim(content="Built APIs in Python", source_type="resume"):
    return SimpleNamespace(
        id=uuid.uuid4(),
        content=content,
        source_type=source_type,
        source_ref=None,
        claim_type="work_experience",
        group_id=None,
        group=None,
        group_key=None,
        date_range=None,
        keywords=None,
    )


@pytest.fixture
def models(monkeypatch):
    """Wire a fake Jev and writer into the app; tests replace `.jev` / `.writer` choices."""
    fakes = SimpleNamespace(jev=FakeJev(), writer=FakeWriter())

    def resolve(task):
        assert task in (TaskName.REQUIREMENT_CLASSIFICATION, TaskName.REQUIREMENT_WRITING)
        client = fakes.jev if task == TaskName.REQUIREMENT_CLASSIFICATION else MagicMock()
        return SimpleNamespace(client=client, model=f"test-{task.value}")

    monkeypatch.setattr("app.services.requirement_scorer.resolve_llm", resolve)
    monkeypatch.setattr("app.services.requirement_writer.resolve_llm", resolve)
    monkeypatch.setattr("app.core.llm_utils.llm_parse", lambda *a, **k: fakes.writer(*a, **k))
    monkeypatch.setattr("app.core.llm_call_logger.log_llm_call", lambda **k: None)

    # The combined scorer must never run under split.
    combined = MagicMock(side_effect=AssertionError("combined scorer called"))
    monkeypatch.setattr("app.services.chunk_matcher.llm_parse_with_retry", combined)

    monkeypatch.setattr("app.services.chunk_matcher.settings.matching_mode", "vector")
    monkeypatch.setattr("app.services.chunk_matcher.settings.scoring_pipeline", "split")
    monkeypatch.setattr("app.clients.embedding_client.embed_text", lambda *a, **k: [0.1] * 1536)
    monkeypatch.setattr(
        "app.services.chunk_matcher._retrieve_top_k_experience_chunks",
        lambda *a, **k: [_claim()],
    )
    return fakes


def _score(**kwargs):
    args = {
        "candidate_header": "[CANDIDATE]\nName: Sam",
        "section": "Requirements",
        "job_requirement": "[BULLET] Python",
        "grouped_context": "Additional Context\n  • Built APIs in Python",
        "labeled_context": "Additional Context\n  • Built APIs in Python  [resume]",
        "available_sources": {"resume"},
    }
    return score_requirement_split(**(args | kwargs))


# ---------------------------------------------------------------------------
# One requirement
# ---------------------------------------------------------------------------


def test_first_scoring_classifies_then_writes(models):
    result = _score()

    [call] = models.jev.calls
    assert list(call.questions) == ["match_score", "semantic_type", "show"]
    assert "-1" in call.questions["match_score"]["criteria"]
    assert "[resume]" not in call.state  # Jev reads the benchmarked, unlabeled context
    [written] = models.writer.prompts
    assert "[resume]" in written and "Score: strong match" in written
    assert (result.score, result.semantic_type) == (2, "job_requirement")
    assert result.advocacy_blurb == "Sam built it."
    assert result.experience_sources == ["resume"]
    assert result.sets_type and result.sets_flags
    assert result.classification["model"] == "jev-test"
    assert result.classification["answers"]["match_score"] == {"choice": "2"}


def test_a_gap_gets_an_explanation_only(models):
    models.jev.choices["match_score"] = "0"
    models.writer = FakeWriter(GAP_WRITING)

    result = _score()

    assert (result.score, result.advocacy_blurb, result.experience_sources) == (0, None, [])
    assert result.rationale == "No evidence of it was found."


@pytest.mark.parametrize(
    "choices",
    [
        {"match_score": "-1"},
        {"match_score": "2", "semantic_type": "compensation"},  # overridden by a rule
        {"match_score": "0", "semantic_type": "company_description"},  # never a gap
    ],
)
def test_nothing_is_written_when_there_is_no_score(models, choices):
    models.jev.choices.update(choices)

    result = _score()

    assert result.score == -1
    assert result.rationale.startswith("Not scored: ")
    assert models.writer.prompts == []
    # The raw answer is kept even when a rule overrides it.
    assert result.classification["answers"]["match_score"] == {"choice": choices["match_score"]}


def test_forced_score_cannot_be_declined_or_hidden(models):
    models.jev.choices.update(match_score="1", semantic_type="compensation")

    result = _score(force_score=True, first_scoring=True)

    [call] = models.jev.calls
    assert "-1" not in call.questions["match_score"]["criteria"]
    assert "not scored" in call.questions["match_score"]["instructions"]
    assert "show" not in call.questions
    assert result.score == 1  # the never-scored rule does not apply
    assert not result.sets_flags
    assert len(models.writer.prompts) == 1


def test_rescore_asks_only_for_the_score_and_keeps_the_stored_type(models):
    models.jev.choices["match_score"] = "0"
    models.writer = FakeWriter(GAP_WRITING)

    result = _score(first_scoring=False, stored_type="role_description")

    assert list(models.jev.calls[0].questions) == ["match_score"]
    assert (result.score, result.semantic_type) == (0, "role_description")
    assert not result.sets_type and not result.sets_flags


@pytest.mark.parametrize(
    "probability,expected,adjusted_from",
    [(0.95, 2, None), (0.6, 2, None), (0.59, 1, 2), (0.5, 1, 2)],
)
@pytest.mark.parametrize("path", ["first", "rescore", "forced"])
def test_a_strong_answer_that_is_not_sure_is_scored_partial_and_written_as_partial(
    models, path, probability, expected, adjusted_from
):
    models.jev.choices["match_score"] = "2"
    models.jev.probabilities["match_score"] = {"2": probability, "1": 1 - probability}
    kwargs = {
        "first": {},
        "rescore": {"first_scoring": False, "stored_type": "job_requirement"},
        "forced": {"force_score": True},
    }[path]

    result = _score(**kwargs)

    assert result.score == expected
    assert result.classification["adjusted_from"] == adjusted_from
    assert f"Score: {'strong' if expected == 2 else 'partial'} match" in models.writer.prompts[0]
    # Jev's own answer is kept as it was given.
    assert result.classification["answers"]["match_score"]["choice"] == "2"


def test_confidence_adjustment_comes_before_the_type_rules(models):
    """A sure-looking strong answer on pay is still not scored; an unsure one on a company
    description still stops being a gap or partial correctly."""
    models.jev.choices.update(match_score="2", semantic_type="compensation")
    models.jev.probabilities["match_score"] = {"2": 0.5, "1": 0.5}

    result = _score()

    assert result.score == -1 and result.classification["adjusted_from"] == 2


@pytest.mark.parametrize("forced,expected", [(False, -1), (True, 0)])
def test_rescore_does_not_turn_a_company_introduction_into_a_gap(models, forced, expected):
    models.jev.choices["match_score"] = "0"
    models.writer = FakeWriter(GAP_WRITING)

    result = _score(first_scoring=False, stored_type="company_description", force_score=forced)

    assert result.score == expected
    assert (models.writer.prompts == []) == (expected == -1)


def test_an_answer_outside_the_options_is_a_failure(models):
    models.jev.choices["match_score"] = "7"

    with pytest.raises(JevResponseError):
        _score()
    assert models.writer.prompts == []


def test_writer_is_retried_until_its_sources_are_in_the_context(models):
    invented = GOOD_WRITING.model_copy(update={"experience_sources": ["github"]})
    models.writer = FakeWriter(invented, GOOD_WRITING)

    assert _score().experience_sources == ["resume"]
    assert len(models.writer.prompts) == 2


def test_writer_that_never_passes_the_checks_is_a_failure(models):
    models.writer = FakeWriter(GAP_WRITING)  # a strong match with no blurb

    with pytest.raises(ValueError, match="advocacy_blurb"):
        _score()
    assert len(models.writer.prompts) == 3


def test_labeled_context_names_every_claims_source():
    claims = [
        _claim("Did a thing", "resume"),
        _claim("Answered a question", "gap_response"),
    ]

    plain = _build_grouped_context(claims)
    labeled = _build_grouped_context(claims, label_all=True)

    assert "[" not in plain
    assert "• Did a thing  [resume]" in labeled
    assert "• Answered a question  [gap_response]" in labeled


# ---------------------------------------------------------------------------
# New tailoring
# ---------------------------------------------------------------------------


def _posting_chunk(position, content="Python", chunk_type="bullet", section="Requirements"):
    return SimpleNamespace(
        position=position, content=content, chunk_type=chunk_type, section=section
    )


def _enrich(chunks):
    db = MagicMock()
    added = []
    db.add.side_effect = added.append
    with (
        patch("app.clients.database.SessionLocal", return_value=db),
        patch("app.services.chunk_matcher.extract_chunks", return_value=chunks),
        patch(
            "app.services.chunk_matcher.detect_job_content_bounds",
            return_value=JobContentBounds(),
        ),
    ):
        enrich_job_chunks(uuid.uuid4(), "# Job", {}, user_id=uuid.uuid4())
    return added


def test_new_tailoring_saves_split_flags_and_classification(models):
    models.jev.choices["semantic_type"] = "company_description"

    [header, saved] = _enrich(
        [_posting_chunk(0, "About us", "header", None), _posting_chunk(1, "We build tools")]
    )

    # The combined pipeline's type rule would mark this as not included; split does not.
    assert (saved.match_score, saved.include_in_scoring, saved.should_render) == (2, True, True)
    assert (saved.semantic_type, saved.evaluation_status) == ("company_description", "scored")
    assert saved.classification["pipeline"] == "split"
    assert header.classification is None
    assert len(models.jev.calls) == 1


def test_new_tailoring_not_scored_item_is_skipped_not_failed(models):
    models.jev.choices["match_score"] = "-1"

    [saved] = _enrich([_posting_chunk(0)])

    assert (saved.match_score, saved.evaluation_status) == (-1, "skipped")
    assert saved.include_in_scoring is True


@pytest.mark.parametrize("failing", ["jev", "writer"])
def test_new_tailoring_failure_waits_for_a_first_scoring(models, failing):
    if failing == "jev":
        models.jev.error = JevConnectionError("ReadTimeout after 5 attempts", 5)
    else:
        models.writer = FakeWriter(RuntimeError("model unavailable"))

    [saved] = _enrich([_posting_chunk(0)])

    assert (saved.match_score, saved.evaluation_status) == (-1, "error")
    assert saved.semantic_type is None
    assert saved.classification == PENDING
    assert saved.include_in_scoring is True  # so a refresh retries it


def test_new_tailoring_scoring_timeout_waits_for_a_first_scoring(models, monkeypatch):
    monkeypatch.setattr("app.services.chunk_matcher._CHUNK_SCORING_TIMEOUT_SECONDS", 0.05)
    models.jev.delay = 0.5

    [saved] = _enrich([_posting_chunk(0)])

    assert (saved.evaluation_status, saved.classification) == ("error", PENDING)


def test_new_tailoring_content_filter_is_not_retried(models):
    request = httpx.Request("POST", "https://example.invalid")
    blocked = openai.BadRequestError(
        "blocked",
        response=httpx.Response(400, request=request),
        body={"code": "content_filter"},
    )
    models.writer = FakeWriter(blocked)

    [saved] = _enrich([_posting_chunk(0)])

    assert saved.excluded_reason == "content_filter"
    assert (saved.include_in_scoring, saved.semantic_type) == (False, None)
    assert saved.classification is None


# ---------------------------------------------------------------------------
# Refresh and single rescore (the gap answer uses the single rescore)
# ---------------------------------------------------------------------------


def _stored_chunk(**kwargs):
    fields = {
        "id": uuid.uuid4(),
        "job_id": uuid.uuid4(),
        "chunk_type": "bullet",
        "section": "Requirements",
        "content": "Python",
        "embedding": [0.1],
        "match_score": 1,
        "semantic_type": "job_requirement",
        "should_render": True,
        "include_in_scoring": True,
        "evaluation_status": "scored",
        "classification": None,
    }
    return SimpleNamespace(**(fields | kwargs))


def _refresh(chunk):
    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [chunk]
    with patch("app.clients.database.SessionLocal", return_value=db):
        refresh_job_chunks(uuid.uuid4(), "tailoring-id", {}, user_id=uuid.uuid4())


def _rescore(chunk, **kwargs):
    db = MagicMock()
    db.get.return_value = chunk
    db.query.return_value.options.return_value.filter.return_value.all.return_value = []
    with patch("app.clients.database.SessionLocal", return_value=db):
        re_enrich_single_chunk("chunk-id", {}, user_id=uuid.uuid4(), **kwargs)


@pytest.mark.parametrize("path", [_refresh, _rescore])
def test_rescore_keeps_the_stored_type_and_the_users_flags(models, path):
    models.jev.choices.update(match_score="2", semantic_type="legal")
    chunk = _stored_chunk(semantic_type="other", should_render=False)

    path(chunk)

    assert list(models.jev.calls[0].questions) == ["match_score"]
    assert (chunk.match_score, chunk.semantic_type) == (2, "other")
    assert (chunk.should_render, chunk.include_in_scoring) == (False, True)
    assert chunk.classification["pipeline"] == "split"
    assert chunk.evaluation_status == "scored"


@pytest.mark.parametrize("path", [_refresh, _rescore])
def test_rescore_classifies_a_requirement_that_has_no_score_yet(models, path):
    models.jev.choices.update(semantic_type="compensation")
    # Added by hand, or excluded by bounds detection with a placeholder type.
    chunk = _stored_chunk(match_score=None, semantic_type="other", evaluation_status="skipped")

    path(chunk)

    assert list(models.jev.calls[0].questions) == ["match_score", "semantic_type"]
    assert chunk.semantic_type == "compensation"
    assert chunk.match_score == 2  # the user asked for it, so no first-scoring rule
    assert (chunk.should_render, chunk.include_in_scoring) == (True, True)


@pytest.mark.parametrize("path", [_refresh, _rescore])
def test_retry_after_a_failed_first_scoring_applies_the_rules(models, path):
    models.jev.choices.update(semantic_type="location")
    chunk = _stored_chunk(
        match_score=-1, semantic_type=None, evaluation_status="error", classification=dict(PENDING)
    )

    path(chunk)

    assert list(models.jev.calls[0].questions) == ["match_score", "semantic_type", "show"]
    assert (chunk.match_score, chunk.semantic_type) == (-1, "location")
    assert (chunk.should_render, chunk.include_in_scoring) == (False, False)
    assert chunk.evaluation_status == "skipped"
    assert "pending_first_scoring" not in chunk.classification


def test_failed_refresh_of_a_pending_requirement_stays_pending(models):
    models.jev.error = JevConnectionError("down")
    chunk = _stored_chunk(match_score=-1, semantic_type=None, classification=dict(PENDING))

    _refresh(chunk)

    assert (chunk.evaluation_status, chunk.classification) == ("error", PENDING)


def test_failed_refresh_keeps_type_and_flags(models):
    models.jev.error = JevConnectionError("down")
    chunk = _stored_chunk(should_render=False, classification={"pipeline": "split"})

    _refresh(chunk)

    assert (chunk.match_score, chunk.evaluation_status) == (-1, "error")
    assert (chunk.semantic_type, chunk.should_render) == ("job_requirement", False)
    assert chunk.classification is None  # it no longer describes the stored score


def test_failed_single_rescore_leaves_the_requirement_unchanged(models):
    models.jev.error = JevConnectionError("down")
    chunk = _stored_chunk()
    before = json.dumps(vars(chunk), default=str)

    _rescore(chunk)

    assert json.dumps(vars(chunk), default=str) == before


def test_single_rescore_passes_force_score_through(models):
    models.jev.choices["match_score"] = "1"

    _rescore(_stored_chunk(), force_score=True)

    assert "-1" not in models.jev.calls[0].questions["match_score"]["criteria"]


def test_combined_rescore_clears_the_split_record(models, monkeypatch):
    monkeypatch.setattr("app.services.chunk_matcher.settings.scoring_pipeline", "combined")
    monkeypatch.setattr("app.services.chunk_matcher.resolve_llm", lambda task: MagicMock())
    reply = SimpleNamespace(
        results=[
            SimpleNamespace(
                score=0,
                rationale="Gap",
                advocacy_blurb=None,
                experience_sources=[],
                should_render=True,
                include_in_scoring=True,
                semantic_type="other",
            )
        ]
    )
    monkeypatch.setattr("app.services.chunk_matcher.llm_parse_with_retry", lambda *a, **k: reply)
    chunk = _stored_chunk(should_render=False, classification={"pipeline": "split"})

    _rescore(chunk)

    assert (chunk.match_score, chunk.classification) == (0, None)
    assert (chunk.semantic_type, chunk.should_render) == ("job_requirement", False)
    assert models.jev.calls == []


# ---------------------------------------------------------------------------
# Gap analysis on split results
# ---------------------------------------------------------------------------


def test_gap_analysis_asks_only_about_gaps_and_partials_that_are_shown(models):
    """Jev scores a mixed posting; the gap analysis then runs on exactly what was saved."""
    from app.schemas.gaps import GapQuestion
    from app.services.gap_analyzer import run_gap_analysis

    # requirement -> (Jev's answers, expected to be asked about as "gap" / "partial" / None)
    postings = {
        "Strong Python": ({"match_score": "2"}, None),
        "Partial Kubernetes": ({"match_score": "1"}, "partial"),
        "Missing Terraform": ({"match_score": "0"}, "gap"),
        "Role intro, no match": ({"match_score": "0", "semantic_type": "role_description"}, "gap"),
        "Company intro, no match": (
            {"match_score": "0", "semantic_type": "company_description"},
            None,
        ),
        "Pay range, scored": ({"match_score": "2", "semantic_type": "compensation"}, None),
        "Office location": ({"match_score": "0", "semantic_type": "location"}, None),
        "Sign up for alerts": (
            {"match_score": "0", "semantic_type": "other", "show": "hide"},
            None,
        ),
        "Misc, still shown": (
            {"match_score": "0", "semantic_type": "other", "show": "show"},
            "gap",
        ),
    }
    models.jev.per_requirement = {name: own for name, (own, _) in postings.items()}
    saved = _enrich([_posting_chunk(i, name) for i, name in enumerate(postings)])
    for chunk in saved:
        chunk.id = chunk.content  # a stand-in for the generated id

    tailoring = MagicMock()
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = tailoring
    db.query.return_value.filter.return_value.all.return_value = saved
    asked: list[str] = []

    def question(client, model, messages, **kwargs):
        asked.append(messages[1]["content"])
        return GapQuestion(question_for_candidate="Q?", context="ctx")

    with (
        patch("app.clients.database.SessionLocal", return_value=db),
        patch("app.services.gap_analyzer.llm_parse_with_retry", side_effect=question),
        patch("app.services.gap_analyzer.resolve_llm", return_value=MagicMock()),
        patch("app.services.gap_analyzer.sources_to_profile_dict", return_value={"resume": {}}),
        patch("app.services.gap_analyzer.format_sourced_profile", return_value="profile"),
    ):
        run_gap_analysis("tailoring-id")

    result = tailoring.gap_analysis
    expected = {
        kind: [n for n, (_, k) in postings.items() if k == kind] for kind in ("gap", "partial")
    }
    assert [g["job_requirement"] for g in result["gaps"]] == expected["gap"]
    assert [g["job_requirement"] for g in result["partials"]] == expected["partial"]
    assert len(asked) == len(expected["gap"]) + len(expected["partial"])
    # Counts follow the stored scores: the scored pay range was set to not scored by the rules.
    assert result["sourced_claim_count"] == 2  # strong Python and partial Kubernetes
    assert result["unsourced_claim_count"] == len(expected["gap"])
    # The question is written from the stored explanation.
    assert any("No evidence of it was found." in prompt for prompt in asked)


# ---------------------------------------------------------------------------
# Lead-in lines and role introductions, through the real scoring paths
# ---------------------------------------------------------------------------


def test_a_lead_in_line_is_not_scored_and_no_text_is_written(models):
    models.jev.choices.update(match_score="1", semantic_type="job_requirement")

    [saved] = _enrich([_posting_chunk(0, "Minimum Qualifications:", "paragraph")])

    assert (saved.match_score, saved.include_in_scoring, saved.should_render) == (-1, False, True)
    assert saved.evaluation_status == "skipped"
    assert "introduces the items that follow" in saved.match_rationale
    assert models.writer.prompts == []
    assert saved.classification["answers"]["match_score"] == {"choice": "1"}  # Jev's raw answer


def test_a_role_paragraph_scored_as_a_gap_is_not_scored_but_a_bullet_still_is(models):
    models.jev.choices.update(match_score="0", semantic_type="role_description")
    models.writer = FakeWriter(GAP_WRITING)

    paragraph, bullet = _enrich(
        [
            _posting_chunk(0, "We want an Account Executive to run the sales cycle.", "paragraph"),
            _posting_chunk(1, "Run the full sales cycle from first call to contract."),
        ]
    )

    assert (paragraph.match_score, paragraph.include_in_scoring) == (-1, False)
    assert (paragraph.evaluation_status, paragraph.semantic_type) == ("skipped", "role_description")
    assert (bullet.match_score, bullet.include_in_scoring) == (0, True)
    assert len(models.writer.prompts) == 1  # only the bullet is written


@pytest.mark.parametrize("path", [_refresh, _rescore])
def test_a_rescore_does_not_score_a_lead_in_or_turn_a_role_paragraph_into_a_gap(models, path):
    models.jev.choices["match_score"] = "0"
    models.writer = FakeWriter(GAP_WRITING)
    intro = _stored_chunk(
        chunk_type="paragraph", semantic_type="role_description", content="We want a sales rep."
    )
    lead_in = _stored_chunk(chunk_type="paragraph", content="Preferred Qualifications:")

    path(intro)
    path(lead_in)

    assert (intro.match_score, intro.evaluation_status) == (-1, "skipped")
    assert (lead_in.match_score, lead_in.evaluation_status) == (-1, "skipped")
    assert intro.include_in_scoring is True  # a rescore keeps the stored flags
    assert models.writer.prompts == []


def test_a_forced_score_is_still_given_for_a_lead_in(models):
    models.jev.choices["match_score"] = "1"

    result = _score(force_score=True, lead_in=True)

    assert result.score == 1  # the user asked for it


@pytest.mark.parametrize("path", [_refresh, _rescore])
def test_a_forced_score_stays_forced_when_rescored(models, path):
    models.jev.choices.update(match_score="1", semantic_type="role_description")
    chunk = _stored_chunk(
        semantic_type="role_description",
        content="Key job responsibilities",
        classification={"pipeline": "split", "forced": True},
    )

    path(chunk)

    assert "-1" not in models.jev.calls[0].questions["match_score"]["criteria"]
    assert chunk.match_score == 1
    assert chunk.classification["forced"] is True


def test_a_forced_score_stays_forced_through_a_failed_refresh(models):
    models.jev.error = JevConnectionError("down")
    chunk = _stored_chunk(classification={"pipeline": "split", "forced": True})

    _refresh(chunk)

    assert chunk.classification == {"pipeline": "split", "forced": True}
