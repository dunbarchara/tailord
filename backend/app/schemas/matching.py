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


class SplitMatchResult(ChunkMatchResult):
    """A `split` pipeline result. Built by code, never parsed from a model reply (which is why
    these fields are not on ChunkMatchResult). Its score and flags are final."""

    sets_type: bool  # store semantic_type: it was classified in this run
    sets_flags: bool  # store include_in_scoring and should_render: first scoring only
    classification: dict


class RequirementWriting(BaseModel):
    """Writer output in the `split` pipeline. The score and type are decided elsewhere."""

    rationale: str
    advocacy_blurb: str | None = None
    experience_sources: list[ExperienceSourceType] = []
