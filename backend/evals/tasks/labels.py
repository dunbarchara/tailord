"""Label sets and their definitions, written once and used by label-request generation,
scoring, and every adapter (an LLM prompt, or Jev `choice`/`score` criteria).

Definitions copy the production prompt (app/prompts/chunk_matching.py). SEMANTIC_TYPES lives in
app/prompts/requirement_classification.py, which the app also uses."""

from app.prompts.requirement_classification import SEMANTIC_TYPES

__all__ = ["MATCH_SCORES", "SEMANTIC_TYPES"]

# Match score semantics (production scale): -1 not scorable, 0 gap, 1 partial, 2 strong.
MATCH_SCORES: dict[int, str] = {
    -1: "Not a candidate requirement (perk, boilerplate, description); not scored.",
    0: "Gap: the profile contains no explicit evidence for the requirement.",
    1: "Partial: adjacent or limited evidence; does not fully satisfy the requirement.",
    2: "Strong: the profile clearly and explicitly satisfies the requirement.",
}
