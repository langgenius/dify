"""Response schemas of Agent Knowledge Base quality traces, shared by the console and Service API routes."""

from pydantic import Field

from fields.base import ResponseModel


class KnowledgeFSTraceScoresResponse(ResponseModel):
    final: float | None = Field(default=None, ge=0, le=1)
    rerank: float | None = Field(default=None, ge=0, le=1)
    retrieval: float | None = Field(default=None, ge=0, le=1)
