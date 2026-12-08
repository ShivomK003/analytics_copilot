from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ResearchClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    citations: list[str] = Field(min_length=1)


class ResearchAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["answered", "partially_answered", "insufficient_evidence"]
    claims: list[ResearchClaim]
    limitations: list[str]
