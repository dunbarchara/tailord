"""match_score: how well a candidate's retrieved experience matches one job posting chunk.

Production asks for this inside the combined scoring call; here it is a standalone choice so
models can be compared on it alone, on the frozen retrieval artifact. Every model sees the
same candidate header, requirement and retrieved context. The labels, instructions and
rendering live in app/prompts/requirement_classification.py, which the app also uses. The
instructions condense the scoring rubric and critical rules of app/prompts/chunk_matching.py,
plus the intro paragraph rule used for the adjudicated labels.
"""

import json

from app.prompts.requirement_classification import (
    MATCH_SCORE_INSTRUCTIONS,
    MATCH_SCORE_LABELS,
    render_match_state,
)
from evals.store import DATA_DIR, read_artifact, read_labels
from evals.tasks.base import ClassificationTask, EvalItem

LABEL_SOURCES = ("silver:sonnet-5-5", "silver:opus-5-5", "agreed", "adjudicated")
INTRO_PATH = DATA_DIR / "labels" / "intro_paragraphs.json"


def normalize(item: EvalItem, label: str) -> str:
    """An intro paragraph scored as a gap is shown the same way as one never scored, so the
    two count as the same answer, for labels and predictions alike."""
    return "-1" if item.input.get("intro") and label == "0" else label


MATCH_SCORE = ClassificationTask(
    name="match_score",
    labels=MATCH_SCORE_LABELS,
    instructions=MATCH_SCORE_INSTRUCTIONS,
    render_state=render_match_state,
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
