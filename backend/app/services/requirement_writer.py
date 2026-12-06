"""The writing call in the `split` scoring pipeline, and the checks on its reply."""

from collections.abc import Callable, Collection

from app.clients.llm_client import resolve_llm
from app.core.llm_tasks import TaskName
from app.core.llm_utils import LLMCallStats, llm_parse_with_retry
from app.prompts import requirement_writing as prompt
from app.schemas.matching import RequirementWriting


def writing_validator(
    score: int, available_sources: Collection[str]
) -> Callable[[RequirementWriting], None]:
    """A `validate_fn` for one writing call. `score` is the decision (0, 1 or 2) and
    `available_sources` the sources present in the context the writer was given.

    These checks cannot show that the text is actually supported by a cited source.
    """
    if score not in (0, 1, 2):
        raise ValueError(f"nothing is written for score {score}")

    def validate(result: RequirementWriting) -> None:
        if not result.rationale.strip():
            raise ValueError("rationale is empty")
        blurb = (result.advocacy_blurb or "").strip()
        if score == 0:
            if blurb or result.experience_sources:
                raise ValueError("a gap takes a null advocacy_blurb and no experience_sources")
            return
        if not blurb:
            raise ValueError("a strong or partial match needs an advocacy_blurb")
        if not result.experience_sources:
            raise ValueError("a strong or partial match needs at least one experience source")
        if unknown := sorted(set(result.experience_sources) - set(available_sources)):
            raise ValueError(
                f"sources {unknown} are not in the experience shown; "
                f"available: {sorted(available_sources)}"
            )

    return validate


def write_requirement(
    *,
    candidate_header: str,
    job_requirement: str,
    labeled_context: str,
    semantic_type: str,
    score: int,
    available_sources: Collection[str],
    stats_sink: list[LLMCallStats] | None = None,
) -> RequirementWriting:
    """Write the text that supports a decision already made (score 0, 1 or 2)."""
    validate = writing_validator(score, available_sources)
    llm = resolve_llm(TaskName.REQUIREMENT_WRITING)
    return llm_parse_with_retry(
        llm.client,
        model=llm.model,
        messages=[
            {"role": "system", "content": prompt.SYSTEM},
            {
                "role": "user",
                "content": prompt.USER_TEMPLATE.format(
                    candidate_header=candidate_header,
                    job_requirement=job_requirement,
                    labeled_context=labeled_context,
                    semantic_type=semantic_type,
                    score_name=prompt.SCORE_NAMES[score],
                ),
            },
        ],
        response_model=RequirementWriting,
        temperature=prompt.TEMPERATURE,
        validate_fn=validate,
        prompt_name=prompt.PROMPT_NAME,
        stats_sink=stats_sink,
    )
