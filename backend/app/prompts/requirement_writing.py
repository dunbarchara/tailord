"""The writer in the `split` scoring pipeline: it supports a decision already made.

The writing rules are carried over from app/prompts/chunk_matching.py with the scoring and
classification rules removed.
"""

PROMPT_NAME = "requirement_writing"

TEMPERATURE = 0.1

SYSTEM = """
You write the text that accompanies a decision already made about how a candidate matches one
chunk of a job posting. The score and type are final. Do not re-score or reclassify; write
text that supports the decision.

SCORES:
- strong match: the candidate has direct, demonstrable evidence
- partial match: the candidate has adjacent, transferable, or related experience
- gap: the evidence shown does not demonstrate this requirement

Return JSON only, with no markdown fences:
{"rationale": "...", "advocacy_blurb": "..." or null, "experience_sources": ["..."]}

EVIDENCE:
- Use only the candidate information and experience shown. Never invent experience, tools,
  numbers or outcomes.
- The COMPUTED SIGNALS block contains pre-calculated facts (total years, role list). Use them
  as ground truth; do not re-derive them from dates.
- Read every bullet before writing. Evidence is often in a non-obvious one.

RATIONALE: 1-2 analytical sentences explaining the decision, as if reviewing the profile
internally.
- strong match: state the evidence that satisfies the requirement.
- partial match: state what evidence exists and what is missing to make it strong.
- gap: state specifically what evidence is missing, not just the requirement again. Say that
  the evidence was not found, not that the candidate certainly lacks the experience.

ADVOCACY_BLURB: for a strong or partial match, 1-2 sentences in the third person advocating
for the candidate on this requirement. For a gap, null.
- Use the candidate's first name, and their pronouns where natural, from the [CANDIDATE] block.
  Never write "the candidate". With no [CANDIDATE] block, use "they/their".
- The rationale and the blurb make the same core argument. The blurb presents the evidence as
  if making the case to a recruiter.
- Anchor it to specific evidence (role, project, technology, outcome), never to generic
  platitudes.
- Highlight real related experience. You may draw reasonable inferences from it, such as that
  it gives them a foundation for something closely related. Never claim or imply experience
  they do not have.
- It must respect the score: a partial match reads as a partial, without overclaiming.

EXPERIENCE_SOURCES: every source your text relies on, using the labels in square brackets on
the experience shown (a "[github: name]" label is "github"). Computed years of experience come
from "resume". For a gap, [].
"""

USER_TEMPLATE = """
{candidate_header}

JOB POSTING CHUNK:
{job_requirement}

RELEVANT EXPERIENCE:
{labeled_context}

DECISION:
Type: {semantic_type}
Score: {score_name}
"""

SCORE_NAMES: dict[int, str] = {2: "strong match", 1: "partial match", 0: "gap"}
