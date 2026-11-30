from typing import Literal

from pydantic import BaseModel

# Where a claim came from, as stored. Users see these grouped into three names
# (app/services/chunk_display.SOURCE_LABELS).
ExperienceSourceType = Literal[
    "resume",
    "github",
    "github_pr",
    "user_input",
    "gap_response",
    "partial_response",
    "additional_experience",
]


class ChunkMatchResult(BaseModel):
    score: int = 0  # -1=non-evaluable, 0=gap, 1=partial, 2=strong
    rationale: str = ""
    advocacy_blurb: str | None = None  # personal advocacy statement; only for score >= 1
    experience_sources: list[str] = []
    should_render: bool = True
    include_in_scoring: bool = True
    semantic_type: str = "other"


class ChunkMatchBatch(BaseModel):
    results: list[ChunkMatchResult] = []


class RequirementWriting(BaseModel):
    """Writer output in the `split` pipeline. The score and type are decided elsewhere."""

    rationale: str
    advocacy_blurb: str | None = None
    experience_sources: list[ExperienceSourceType] = []
