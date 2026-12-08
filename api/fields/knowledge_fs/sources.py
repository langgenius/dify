"""Request schemas of Agent Knowledge Base sources, shared by the console and Service API routes."""

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeFSSourceDeletePayload(BaseModel):
    expected_revision: int = Field(ge=1, alias="expectedRevision")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSSourceConnectionListQuery(BaseModel):
    cursor: str | None = Field(default=None, min_length=1, max_length=4_096)
    limit: int = Field(default=50, ge=1, le=200)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSSourceConnectionRefreshPayload(BaseModel):
    expected_version: int = Field(ge=1, alias="expectedVersion")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)
