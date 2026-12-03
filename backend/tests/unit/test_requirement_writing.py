"""The writer's reply checks and prompt template in the `split` scoring pipeline."""

import pytest
from pydantic import ValidationError

from app.prompts import requirement_writing as prompt
from app.schemas.matching import RequirementWriting
from app.services.requirement_writer import writing_validator

AVAILABLE = {"resume", "github"}


def reply(blurb="Alex built it.", sources=("resume",), rationale="Because."):
    return RequirementWriting(
        rationale=rationale, advocacy_blurb=blurb, experience_sources=list(sources)
    )


@pytest.mark.parametrize("score", [1, 2])
def test_matches_need_a_blurb_and_a_source_from_the_context(score):
    validate = writing_validator(score, AVAILABLE)
    validate(reply(sources=["resume", "github"]))
    for bad, message in [
        (reply(blurb=None), "needs an advocacy_blurb"),
        (reply(blurb="  "), "needs an advocacy_blurb"),
        (reply(sources=[]), "at least one experience source"),
        (reply(sources=["user_input"]), "not in the experience shown"),
        (reply(rationale=" "), "rationale is empty"),
    ]:
        with pytest.raises(ValueError, match=message):
            validate(bad)


def test_a_gap_takes_neither_blurb_nor_sources():
    validate = writing_validator(0, AVAILABLE)
    validate(reply(blurb=None, sources=[]))
    for bad in (reply(sources=[]), reply(blurb=None)):
        with pytest.raises(ValueError, match="a gap takes"):
            validate(bad)


def test_nothing_is_written_for_an_unscored_item():
    with pytest.raises(ValueError, match="nothing is written"):
        writing_validator(-1, AVAILABLE)


def test_unknown_source_names_are_rejected_by_the_schema():
    with pytest.raises(ValidationError):
        reply(sources=["linkedin"])


def test_user_template_takes_the_decision_and_context():
    text = prompt.USER_TEMPLATE.format(
        candidate_header="[CANDIDATE]",
        job_requirement="[BULLET] Python",
        labeled_context="• Built APIs  [resume]",
        semantic_type="job_requirement",
        score_name=prompt.SCORE_NAMES[1],
    )
    assert "Score: partial match" in text and "[resume]" in text


@pytest.mark.parametrize(
    "written,stored",
    [
        (["github: fastapi-template", "resume"], ["github", "resume"]),
        (["[github: csv-to-api]", "[resume]"], ["github", "resume"]),
        (["github", "github_pr"], ["github", "github_pr"]),
    ],
)
def test_sources_repeated_as_labelled_in_the_context_are_accepted(written, stored):
    parsed = RequirementWriting.model_validate({"rationale": "r", "experience_sources": written})
    assert parsed.experience_sources == stored


def test_a_source_that_is_not_one_of_ours_is_still_refused():
    with pytest.raises(ValueError):
        RequirementWriting.model_validate({"rationale": "r", "experience_sources": ["linkedin"]})
