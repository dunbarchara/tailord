"""match_score: how well a candidate's retrieved experience matches one job posting chunk.

Production asks for this inside the combined scoring call; here it is a standalone choice so
models can be compared on it alone, on the frozen retrieval artifact. Every model sees the
same candidate header, requirement and retrieved context. The instructions condense the
scoring rubric and critical rules of app/prompts/chunk_matching.py, plus the intro paragraph
rule used for the adjudicated labels.
"""

import json
from typing import Any

from evals.store import DATA_DIR, read_artifact, read_labels
from evals.tasks.base import ClassificationTask, EvalItem

MATCH_SCORE_LABELS: dict[str, str] = {
    "2": "strong match: the candidate has direct, demonstrable evidence for this requirement",
    "1": "partial match: the candidate has adjacent, transferable, or related experience",
    "0": "gap: a genuine requirement or qualification, but the candidate lacks evidence for it",
    "-1": "not scored: this chunk is not a requirement; there is nothing a candidate could have "
    "or lack (job title, location, company description or mission, benefits, pay, EEO or legal "
    "text, section header, navigation or apply prompt)",
}

INSTRUCTIONS = """Score how well the candidate's experience matches this chunk of a job posting.
- Use only evidence in the candidate information and relevant experience shown.
- The computed signals are ground truth. For a years-of-experience requirement, if total \
experience meets the threshold choose 2; if it does not, choose 0, never 1.
- A degree is either present or absent; do not infer one.
- Check both listed skills and work experience bullets.
- Do not infer a specific tool from experience with a related tool.
- A paragraph introducing the role or team: choose 2 or 1 if the candidate's experience is \
worth showcasing against it, otherwise -1. Never choose 0 for such a paragraph."""

LABEL_SOURCES = ("silver:sonnet-5-5", "silver:opus-5-5", "agreed", "adjudicated")
INTRO_PATH = DATA_DIR / "labels" / "intro_paragraphs.json"


def render_state(item_input: dict[str, Any]) -> str:
    section = item_input.get("section") or "(none)"
    return (
        f"{item_input['candidate_header']}\n\nSection: {section}\n"
        f"JOB POSTING CHUNK:\n{item_input['job_requirement']}\n\n"
        f"RELEVANT EXPERIENCE:\n{item_input['grouped_context']}"
    )


def normalize(item: EvalItem, label: str) -> str:
    """An intro paragraph scored as a gap is shown the same way as one never scored, so the
    two count as the same answer, for labels and predictions alike."""
    return "-1" if item.input.get("intro") and label == "0" else label


MATCH_SCORE = ClassificationTask(
    name="match_score",
    labels=MATCH_SCORE_LABELS,
    instructions=INSTRUCTIONS,
    render_state=render_state,
    ordinal=("0", "1", "2"),
    normalize=normalize,
)


def load_items() -> list[EvalItem]:
    """Every retrieval item with its labels from each available source."""
    # Imported here: evals.labeling imports evals.tasks.labels, which loads this package.
    from evals.labeling import labels_path
    from evals.retrieval import RETRIEVAL_PATH

    intro = set(json.loads(INTRO_PATH.read_text(encoding="utf-8")))
    by_source: dict[str, dict[str, str]] = {}
    for source in LABEL_SOURCES:
        path = labels_path("match_score", source)
        if path.exists():
            by_source[source] = {r.item_id: str(r.label) for r in read_labels(path)}
    items = []
    for row in read_artifact(RETRIEVAL_PATH)[1]:
        item = EvalItem(
            id=row["id"],
            input={
                "section": row["section"],
                "candidate_header": row["candidate_header"],
                "job_requirement": row["job_requirement"],
                "grouped_context": row["grouped_context"],
                "intro": row["id"] in intro,
            },
            labels={},
        )
        item.labels.update(
            {s: normalize(item, ls[row["id"]]) for s, ls in by_source.items() if row["id"] in ls}
        )
        items.append(item)
    return items
