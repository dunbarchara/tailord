"""Code rules applied to a requirement's semantic type. No model calls.

Both scoring pipelines use SEMANTIC_TYPE_RULES. The rest belongs to `split`, where Jev decides
a score or "not scored" and these rules are the only place code overrides that decision. A
forced score is never overridden: the user asked for it.
"""

from collections.abc import Mapping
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

# `split`: Jev's answer to the score question comes with a probability for each option. A
# "strong" answer whose probability is below this is split with a lower score, and we err toward
# the lower one: a platform that advocates must not overstate experience. On the 478 mock
# requirements, 0.6 keeps 85 strong answers that match their label and 23 that do not (0.8: 79
# and 11; no threshold: 92 and 35). Lowered from 0.8 after real tailorings read as too cautious.
# It applies whatever the request asked (the probabilities hardly differ between asking one
# question and three).
STRONG_MIN_PROBABILITY = 0.6

# The same idea for partial against gap would be a ceiling on the probability Jev gives to gap.
# The data did not support one (it demotes about as many real partials as it corrects), so it is
# off. Set a number here to turn it on.
PARTIAL_MAX_GAP_PROBABILITY: float | None = None

# Bump when a rule changes what the split pipeline stores: comparison results are kept per version.
RULES_VERSION = 4

# `split`: a short line ending in a colon ("Minimum Qualifications:", "We're looking for someone
# who has:") only introduces the items that follow, so there is nothing in it to score. Longer
# text ending in a colon is a sentence with content and is left to Jev.
LEAD_IN_MAX_WORDS = 20
_TRAILING_MARKUP = " \t*_`#>"


def is_lead_in(content: str) -> bool:
    """Whether a chunk is a lead-in line for the chunks after it."""
    text = content.strip().rstrip(_TRAILING_MARKUP)
    return text.endswith(":") and len(text.split()) <= LEAD_IN_MAX_WORDS


def _never_a_gap(semantic_type: str | None, chunk_type: str) -> bool:
    """An introduction to the company, or a paragraph introducing the role, only ever shows a
    candidate what could be showcased; a bullet describing the role can still be a gap."""
    return semantic_type == "company_description" or (
        semantic_type == "role_description" and chunk_type == "paragraph"
    )


# `split`, first scoring: nothing here for a candidate to have or lack.
NEVER_SCORED_TYPES = frozenset({"compensation", "location", "application_info", "legal"})

# `split`: types whose include_in_scoring follows the score, so scored items get refreshed.
_SCORED_IF_RELEVANT_TYPES = frozenset({"company_description", "other"})

# The stored explanation for an item with no score. Avoid the word "error": a rationale
# containing it marks the item as a failed evaluation.
_NOT_SCORED_EXPLANATIONS: dict[str, str] = {
    "company_description": "Not scored: this describes the company, and there is no specific "
    "experience to showcase against it.",
    "role_description": "Not scored: this describes the role in general terms, and there is no "
    "specific experience to showcase against it.",
    "compensation": "Not scored: this describes pay or benefits, not something a candidate "
    "could have or lack.",
    "location": "Not scored: this describes location or working arrangements, not something a "
    "candidate's experience can show.",
    "application_info": "Not scored: this is information about applying, not a requirement.",
    "legal": "Not scored: this is legal or compliance text, not a requirement.",
}
_LEAD_IN_EXPLANATION = (
    "Not scored: this line introduces the items that follow it and is not a requirement itself."
)
_NOT_SCORED_DEFAULT = (
    "Not scored: there is no specific requirement here for experience to be measured against."
)


@dataclass(frozen=True)
class FirstScoring:
    score: int  # -1, 0, 1 or 2
    include_in_scoring: bool
    should_render: bool


def apply_confidence_bias(score: int, probabilities: Mapping[str, float]) -> int:
    """Err toward the lower score when Jev is split. `probabilities` are Jev's, by option name;
    with none reported the score stands."""
    if score == 2 and (p := probabilities.get("2")) is not None and p < STRONG_MIN_PROBABILITY:
        return 1
    if (
        score == 1
        and PARTIAL_MAX_GAP_PROBABILITY is not None
        and probabilities.get("0", 0.0) >= PARTIAL_MAX_GAP_PROBABILITY
    ):
        return 0
    return score


def apply_rescore_rules(
    score: int, semantic_type: str | None, *, chunk_type: str = "bullet", lead_in: bool = False
) -> int:
    """The stored score for a rescore that is not forced. The flags stay as they are, so only
    the rules that keep a lead-in line, or an introduction, from being scored as a gap apply."""
    if lead_in or (_never_a_gap(semantic_type, chunk_type) and score == 0):
        return -1
    return score


def apply_first_scoring_rules(
    score: int,
    semantic_type: str,
    show: bool,
    *,
    chunk_type: str = "bullet",
    lead_in: bool = False,
) -> FirstScoring:
    """The stored score and flags for a requirement scored for the first time.

    `score` is Jev's answer and `show` its yes/no display answer, which only counts for types
    that have no display rule. Rescoring does not use this: it keeps the stored flags.
    """
    paragraph_intro = semantic_type == "role_description" and chunk_type == "paragraph"
    if lead_in or semantic_type in NEVER_SCORED_TYPES:
        score = -1
    elif _never_a_gap(semantic_type, chunk_type) and score == 0:
        score = -1

    include, render = SEMANTIC_TYPE_RULES.get(semantic_type, SEMANTIC_TYPE_RULES["other"])
    if lead_in or paragraph_intro or semantic_type in _SCORED_IF_RELEVANT_TYPES or include is None:
        include = score != -1
    return FirstScoring(
        score=score,
        include_in_scoring=include,
        should_render=show if render is None else render,
    )


def not_scored_explanation(semantic_type: str | None, lead_in: bool = False) -> str:
    if lead_in:
        return _LEAD_IN_EXPLANATION
    return _NOT_SCORED_EXPLANATIONS.get(semantic_type or "", _NOT_SCORED_DEFAULT)
