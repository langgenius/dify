"""How the console shows one revision of an Agent Knowledge Base document.

Shared by the document detail routes, which list a document's revisions, and the document
routes, which show the revision a document is searched by.
"""

from datetime import datetime

from pydantic import Field

from enums.knowledge_fs import KnowledgeFSDocumentRevisionState
from fields.base import ResponseModel


class KnowledgeFSDocumentRevisionResponse(ResponseModel):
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
