"""KnowledgeFS replies that list a document's revisions, read by both document slices."""

from datetime import datetime

from pydantic import AliasChoices, Field, TypeAdapter

from enums.knowledge_fs import KnowledgeFSDocumentRevisionState
from services.knowledge_fs.document_detail.contracts import DocumentRevisionPage
from services.knowledge_fs.remote_replies import KnowledgeFSReply, read_reply


class RevisionReply(KnowledgeFSReply):
    activated_at: datetime | None = None
    content_hash: str
    created_at: datetime
    document_asset_id: str
    document_asset_version: int = Field(ge=1)
    document_id: str
    knowledge_space_id: str
    mime_type: str
    revision: int = Field(ge=1)
    size_bytes: int = Field(ge=0)
    state: KnowledgeFSDocumentRevisionState


class _RevisionPageReply(KnowledgeFSReply):
    data: list[RevisionReply] = Field(validation_alias=AliasChoices("data", "items"))
    next_cursor: str | None = None


_REVISION_PAGE = TypeAdapter(DocumentRevisionPage)


def read_revision_page(body: object, *, subject: str) -> DocumentRevisionPage:
    """One page of revisions; raises ``KnowledgeFSRemoteReplyInvalidError`` naming ``subject`` when it does not fit."""
    return read_reply(_RevisionPageReply, _REVISION_PAGE, body, subject=subject)
