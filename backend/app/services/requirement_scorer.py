"""The `split` scoring pipeline for one job requirement.

Jev classifies and scores, code applies the rules, then a generative model writes the text that
supports the decision. A failure of either model call propagates: the caller records a scoring
error, and there is no fallback to the combined pipeline.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timezone

import structlog

from app.clients.jev_client import JevError, JevResponse, JevResponseError, choice_question
from app.clients.llm_client import ResolvedLLM, resolve_llm
from app.core.llm_tasks import TaskName
from app.core.llm_utils import LLMCallStats
from app.prompts import requirement_classification as prompt
from app.schemas.matching import SplitMatchResult
from app.services.requirement_rules import (
    apply_confidence_bias,
    apply_first_scoring_rules,
    apply_rescore_rules,
    not_scored_explanation,
)
from app.services.requirement_writer import write_requirement

logger = structlog.get_logger(__name__)

PIPELINE = "split"


@dataclass
class ScoringStats:
    """What a scoring run's model calls used. Pass one to collect it (the eval harness does);
    each list gets one entry per call, including retried writing calls, which are billed too."""

    classification: list[LLMCallStats] = field(default_factory=list)
    writing: list[LLMCallStats] = field(default_factory=list)
    combined: list[LLMCallStats] = field(default_factory=list)


@dataclass(frozen=True)
class Classification:
    score: int  # Jev's answer, before any code rule
    semantic_type: str | None  # None when it was not asked
    show: bool | None  # None when it was not asked
    model: str  # the model version that answered
    answers: dict[str, dict]  # raw answers with probabilities, kept for later analysis


def build_questions(*, forced: bool, ask_type: bool, ask_show: bool) -> dict[str, dict]:
    labels = dict(prompt.MATCH_SCORE_LABELS)
    instructions = prompt.MATCH_SCORE_INSTRUCTIONS
    if forced:
        del labels["-1"]
        instructions += prompt.FORCED_SCORE_NOTE
    questions = choice_question(instructions, labels, question_id="match_score")
    if ask_type:
        questions |= choice_question(
            prompt.SEMANTIC_TYPE_INSTRUCTIONS, prompt.SEMANTIC_TYPES, question_id="semantic_type"
        )
    if ask_show:
        questions |= choice_question(
            prompt.SHOW_INSTRUCTIONS, prompt.SHOW_LABELS, question_id="show"
        )
    return questions


def _ask_jev(
    llm: ResolvedLLM,
    state: str,
    questions: dict[str, dict],
    stats_sink: list[LLMCallStats] | None = None,
) -> JevResponse:
    """One Jev request, logged and metered like the app's other model calls."""
    from app.core.llm_call_logger import log_llm_call
    from app.core.llm_pricing import compute_cost_usd
    from app.metrics import LLM_CALL_DURATION_MS, LLM_ERRORS_TOTAL, LLM_TOKENS_TOTAL
    from app.telemetry import get_tracer

    name = prompt.PROMPT_NAME
    with get_tracer("tailord.llm").start_as_current_span("llm.call") as span:
        span.set_attribute("llm.model", llm.model)
        span.set_attribute("llm.prompt_type", name)
        try:
            response = llm.client.system_one(llm.model, state, questions)
        except JevError as exc:
            LLM_ERRORS_TOTAL.labels(
                model=llm.model, prompt_type=name, error_type=type(exc).__name__
            ).inc()
            logger.warning(
                "llm_error",
                prompt_name=name,
                model=llm.model,
                attempts=exc.attempts,
                error=str(exc),
            )
            raise
        usage = response.usage
        span.set_attribute("llm.input_tokens", usage.input_tokens)
        span.set_attribute("llm.output_tokens", usage.output_tokens)
        span.set_attribute("llm.latency_ms", response.latency_ms)

    if stats_sink is not None:
        stats_sink.append(
            LLMCallStats(usage.input_tokens, usage.output_tokens, 0, response.latency_ms, None)
        )
    logger.info(
        "llm_call_complete",
        prompt_name=name,
        model=llm.model,
        answered_by=response.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost_usd=compute_cost_usd(
            model=llm.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
        ),
        attempts=response.attempts,
        latency_ms=response.latency_ms,
    )
    LLM_CALL_DURATION_MS.labels(model=llm.model, prompt_type=name).observe(response.latency_ms)
    for direction, tokens in (("input", usage.input_tokens), ("output", usage.output_tokens)):
        LLM_TOKENS_TOTAL.labels(model=llm.model, prompt_type=name, direction=direction).inc(tokens)
    log_llm_call(
        call_type="llm",
        model=llm.model,
        prompt_name=name,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        latency_ms=response.latency_ms,
    )
    return response


def classify_requirement(
    state: str,
    *,
    forced: bool,
    ask_type: bool,
    ask_show: bool,
    stats_sink: list[LLMCallStats] | None = None,
) -> Classification:
    questions = build_questions(forced=forced, ask_type=ask_type, ask_show=ask_show)
    response = _ask_jev(
        resolve_llm(TaskName.REQUIREMENT_CLASSIFICATION), state, questions, stats_sink
    )

    choices: dict[str, str] = {}
    for name, question in questions.items():
        choice = response.answers[name].choice
        if choice not in question["criteria"]:
            raise JevResponseError(f"'{choice}' is not one of the options for question '{name}'")
        choices[name] = choice

    return Classification(
        score=int(choices["match_score"]),
        semantic_type=choices.get("semantic_type"),
        show=choices["show"] == "show" if ask_show else None,
        model=response.model,
        answers={
            name: answer.model_dump(exclude={"type"}) for name, answer in response.answers.items()
        },
    )


def score_requirement_split(
    *,
    candidate_header: str,
    section: str | None,
    job_requirement: str,
    grouped_context: str,
    labeled_context: str,
    available_sources: Collection[str],
    force_score: bool = False,
    first_scoring: bool = True,
    stored_type: str | None = None,
    stats: ScoringStats | None = None,
    chunk_type: str = "bullet",
    lead_in: bool = False,
) -> SplitMatchResult:
    """Score one requirement.

    `grouped_context` is what Jev reads (the benchmarked rendering) and `labeled_context` the
    writer's copy, with the source of every claim.

    First scoring: Jev also answers the type and show questions, and the code rules set the
    score and flags. Rescoring keeps the stored type and flags, asking for the type only when
    there is none; the one rule it applies is that a company introduction is never a gap. A
    forced score is always a rescore, and no rule changes it: the user asked for it.
    """
    first_scoring = first_scoring and not force_score
    ask_type = first_scoring or not stored_type

    classification = classify_requirement(
        prompt.render_match_state(
            {
                "candidate_header": candidate_header,
                "section": section,
                "job_requirement": job_requirement,
                "grouped_context": grouped_context,
            }
        ),
        forced=force_score,
        ask_type=ask_type,
        ask_show=first_scoring,
        stats_sink=stats.classification if stats else None,
    )
    semantic_type = classification.semantic_type if ask_type else stored_type

    # Jev's answer, adjusted when it is split between two scores; the writer follows the result.
    probabilities = classification.answers["match_score"].get("probabilities") or {}
    biased = apply_confidence_bias(classification.score, probabilities)
    score = biased
    flags: dict[str, bool] = {}
    if first_scoring:
        outcome = apply_first_scoring_rules(
            score, semantic_type, classification.show, chunk_type=chunk_type, lead_in=lead_in
        )
        score = outcome.score
        flags = {
            "include_in_scoring": outcome.include_in_scoring,
            "should_render": outcome.should_render,
        }
    elif not force_score:
        score = apply_rescore_rules(score, semantic_type, chunk_type=chunk_type, lead_in=lead_in)

    if score == -1:
        rationale, blurb, sources = not_scored_explanation(semantic_type, lead_in), None, []
    else:
        writing = write_requirement(
            candidate_header=candidate_header,
            job_requirement=job_requirement,
            labeled_context=labeled_context,
            semantic_type=semantic_type,
            score=score,
            available_sources=available_sources,
            stats_sink=stats.writing if stats else None,
        )
        rationale = writing.rationale.strip()
        blurb = (writing.advocacy_blurb or "").strip() or None
        sources = list(dict.fromkeys(writing.experience_sources))

    return SplitMatchResult(
        score=score,
        rationale=rationale,
        advocacy_blurb=blurb,
        experience_sources=sources,
        semantic_type=semantic_type,
        sets_type=ask_type,
        sets_flags=first_scoring,
        classification={
            "pipeline": PIPELINE,
            "model": classification.model,
            "answers": classification.answers,
            "adjusted_from": classification.score if biased != classification.score else None,
            "forced": force_score,
            "scored_at": datetime.now(timezone.utc).isoformat(),
        },
        **flags,
    )
