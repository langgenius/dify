"""Response schemas of Agent Knowledge Base settings, shared by the console and Service API routes."""

from pydantic import Field

from fields.base import ResponseModel


class KnowledgeFSActiveProfileRevisions(ResponseModel):
    embedding: int | None = Field(default=None, ge=1)
    retrieval: int | None = Field(default=None, ge=1)
