"""What Jev is asked about one job requirement (the `split` scoring pipeline).

The eval tasks import these texts, so the app and the benchmarks cannot drift apart. Changing
any label or instruction text invalidates stored eval results for that task.
"""

from collections.abc import Mapping
from typing import Any

# Name used in call logs and metrics.
PROMPT_NAME = "requirement_classification"

# ── Match score (production scale, as the string labels Jev chooses between) ──

MATCH_SCORE_LABELS: dict[str, str] = {
    "2": "strong match: the candidate has direct, demonstrable evidence for this requirement",
    "1": "partial match: the candidate has adjacent, transferable, or related experience",
    "0": "gap: a genuine requirement or qualification, but the candidate lacks evidence for it",
    "-1": "not scored: this chunk is not a requirement; there is nothing a candidate could have "
    "or lack (job title, location, company description or mission, benefits, pay, EEO or legal "
    "text, section header, navigation or apply prompt)",
}

MATCH_SCORE_INSTRUCTIONS = """Score how well the candidate's experience matches this chunk of a job posting.
- Use only evidence in the candidate information and relevant experience shown.
- The computed signals are ground truth. For a years-of-experience requirement, if total \
experience meets the threshold choose 2; if it does not, choose 0, never 1.
- A degree is either present or absent; do not infer one.
- Check both listed skills and work experience bullets.
- Do not infer a specific tool from experience with a related tool.
- A paragraph introducing the role or team: choose 2 or 1 if the candidate's experience is \
worth showcasing against it, otherwise -1. Never choose 0 for such a paragraph."""

# Appended when the user forces a score; "-1" is then removed from the choices.
FORCED_SCORE_NOTE = """
- The user asked for a score, so "not scored" is not available. Even if this is not a \
traditional requirement, judge how relevant the candidate's background is to it: 0 for no \
meaningful connection, 1 for adjacent relevance, 2 for direct alignment."""

# ── Semantic type (definitions copy app/prompts/chunk_matching.py) ──

SEMANTIC_TYPES: dict[str, str] = {
    "job_requirement": "a skill, qualification, or experience requirement the candidate must "
    "demonstrate",
    "role_description": "responsibilities, duties, what the person will do day-to-day",
    "company_description": "information about the company (products, scale, mission, culture, "
    "team)",
    "compensation": "salary range, equity, bonuses, 401K, benefits, PTO",
    "location": "office location, remote/hybrid policy, relocation",
    "application_info": "how to apply, EEO statements, deadlines, contact details",
    "legal": "legal boilerplate, criminal history disclosures, compliance text",
    "other": "anything that doesn't fit the above",
}

SEMANTIC_TYPE_INSTRUCTIONS = (
    "Classify this chunk of a job posting into the category that best describes what it "
    "says. Judge the chunk's own content; the section heading is context only."
)

# ── Show or hide (only used when the semantic type is "other") ──

SHOW_LABELS: dict[str, str] = {
    "show": "legitimate job posting content that helps a candidate understand the role or company",
    "hide": "job board chrome or legal boilerplate: navigation, sign-up or job alert prompts, "
    "image-only content, bare links, cookie or footer text",
}

SHOW_INSTRUCTIONS = (
    "Should this chunk appear in a clean view of the job posting? When in doubt, choose show."
)


def render_match_state(item: Mapping[str, Any]) -> str:
    """The text Jev reads. `item` needs candidate_header, section, job_requirement and
    grouped_context."""
    section = item.get("section") or "(none)"
    return (
        f"{item['candidate_header']}\n\nSection: {section}\n"
        f"JOB POSTING CHUNK:\n{item['job_requirement']}\n\n"
        f"RELEVANT EXPERIENCE:\n{item['grouped_context']}"
    )
