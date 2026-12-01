"""Stored experience sources are shown under three names."""

from typing import get_args

from app.schemas.llm_outputs import AdvocacyStatement
from app.schemas.matching import ExperienceSourceType
from app.services.chunk_display import SOURCE_LABELS, source_labels


def test_every_stored_source_has_one_of_three_names():
    assert set(SOURCE_LABELS) == set(get_args(ExperienceSourceType))
    assert set(SOURCE_LABELS.values()) == {"Resume", "GitHub", "Additional Context"}


def test_sources_sharing_a_name_are_listed_once():
    stored = ["gap_response", "resume", "user_input", "github_pr", "github"]
    assert source_labels(stored) == ["Additional Context", "Resume", "GitHub"]


def test_saved_letters_with_the_old_name_still_validate():
    statement = AdvocacyStatement(header="h", body="b", sources=["Resume", "Direct Input"])
    assert statement.sources == ["Resume", "Additional Context"]
