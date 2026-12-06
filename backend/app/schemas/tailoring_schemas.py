from typing import Literal

from pydantic import BaseModel, model_validator


class TailoringCreate(BaseModel):
    job_url: str | None = None
    company: str | None = None
    title: str | None = None
    description: str | None = None
    skip_validation: bool = False
    # Which scoring pipeline to use for this tailoring, instead of the server's setting. For
    # comparing the two (the new-tailoring page offers it with ?debug=1).
    scoring_pipeline: Literal["combined", "split"] | None = None

    @model_validator(mode="after")
    def check_input(self) -> "TailoringCreate":
        has_url = bool(self.job_url and self.job_url.strip())
        has_manual = bool(self.company and self.title and self.description)
        if not has_url and not has_manual:
            raise ValueError("Provide a job URL or fill in company, title, and description.")
        return self
