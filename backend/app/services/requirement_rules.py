"""Code rules applied to a requirement's semantic type. No model calls.

Both scoring pipelines use SEMANTIC_TYPE_RULES. The rest belongs to `split`, where Jev decides
a score or "not scored" and these rules are the only place code overrides that decision. A
forced score is never overridden: the user asked for it.
"""

from dataclasses import dataclass

# (include_in_scoring, should_render) — None means "use the model's answer"
SEMANTIC_TYPE_RULES: dict[str, tuple[bool | None, bool | None]] = {
    "job_requirement": (True, True),
    "role_description": (True, True),
    "company_description": (False, True),  # not a candidate requirement, but render
    "compensation": (False, True),  # not a candidate requirement, but render
    "location": (False, False),
    "application_info": (False, False),
    "legal": (False, False),
    "other": (None, None),  # the model decides both
}

# `split`, first scoring: nothing here for a candidate to have or lack.
NEVER_SCORED_TYPES = frozenset({"compensation", "location", "application_info", "legal"})

# `split`: types whose include_in_scoring follows the score, so scored items get refreshed.
_SCORED_IF_RELEVANT_TYPES = frozenset({"company_description", "other"})

# The stored explanation for an item with no score. Avoid the word "error": a rationale
# containing it marks the item as a failed evaluation.
_NOT_SCORED_EXPLANATIONS: dict[str, str] = {
    "company_description": "Not scored: this describes the company, and there is no specific "
    "experience to showcase against it.",
    "compensation": "Not scored: this describes pay or benefits, not something a candidate "
    "could have or lack.",
    "location": "Not scored: this describes location or working arrangements, not something a "
    "candidate's experience can show.",
    "application_info": "Not scored: this is information about applying, not a requirement.",
    "legal": "Not scored: this is legal or compliance text, not a requirement.",
}
_NOT_SCORED_DEFAULT = (
    "Not scored: there is no specific requirement here for experience to be measured against."
)


@dataclass(frozen=True)
class FirstScoring:
    score: int  # -1, 0, 1 or 2
    include_in_scoring: bool
    should_render: bool


def apply_rescore_rules(score: int, semantic_type: str | None) -> int:
    """The stored score for a rescore that is not forced. The flags stay as they are, so only
    the rule that keeps a company introduction from becoming a gap applies."""
    return -1 if semantic_type == "company_description" and score == 0 else score


def apply_first_scoring_rules(score: int, semantic_type: str, show: bool) -> FirstScoring:
    """The stored score and flags for a requirement scored for the first time.

    `score` is Jev's answer and `show` its yes/no display answer, which only counts for types
    that have no display rule. Rescoring does not use this: it keeps the stored flags.
    """
    if semantic_type in NEVER_SCORED_TYPES:
        score = -1
    elif semantic_type == "company_description" and score == 0:
        score = -1  # a company introduction is never a gap

    include, render = SEMANTIC_TYPE_RULES.get(semantic_type, SEMANTIC_TYPE_RULES["other"])
    if semantic_type in _SCORED_IF_RELEVANT_TYPES or include is None:
        include = score != -1
    return FirstScoring(
        score=score,
        include_in_scoring=include,
        should_render=show if render is None else render,
    )


def not_scored_explanation(semantic_type: str | None) -> str:
    return _NOT_SCORED_EXPLANATIONS.get(semantic_type or "", _NOT_SCORED_DEFAULT)
