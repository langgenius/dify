"""Request schemas every Agent Knowledge Base area shares, on the console and Service API routes."""

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeFSCursorQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSExpectedRevisionPayload(BaseModel):
    # The body of a delete that must name the revision it expects; each resource registers its own schema name.
    expected_revision: int = Field(ge=1, alias="expectedRevision")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)
