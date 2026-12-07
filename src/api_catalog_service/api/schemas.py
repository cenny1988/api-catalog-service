from __future__ import annotations

from pydantic import BaseModel, Field


class PublishDomainRequest(BaseModel):
    domain: str = Field(
        ...,
        min_length=1,
        max_length=64,
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$",
    )
    public_openapi_yaml: str = Field(..., min_length=10, max_length=2_000_000)
    raw_openapi_yaml: str | None = Field(default=None, max_length=2_000_000)
    fail_on_governance_issues: bool = Field(default=False)


class ProblemDetail(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    instance: str
