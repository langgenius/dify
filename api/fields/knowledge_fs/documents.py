"""Request schemas of Agent Knowledge Base documents, shared by the console and Service API routes."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fields.knowledge_fs.common import KnowledgeFSCursorQuery, KnowledgeFSExpectedRevisionPayload


class KnowledgeFSDocumentReferenceQuery(BaseModel):
    document_asset_id: str = Field(min_length=1, max_length=255)
    document_asset_version: int = Field(ge=1)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSMetadataFieldListQuery(BaseModel):
    cursor: str | None = Field(default=None, min_length=1, max_length=1_000)
    limit: int = Field(default=100, ge=1, le=100)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSBackgroundTaskListQuery(BaseModel):
    task_ids: str | None = Field(
        default=None,
        max_length=3699,
        pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(,[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}){0,99}$",
        description="Comma-separated document or document_bulk task IDs for an exact lookup",
    )
    cursor: str | None = Field(default=None, min_length=1, max_length=8_192)
    limit: int = Field(default=50, ge=1, le=100)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSDocumentDeletePayload(KnowledgeFSExpectedRevisionPayload):
    pass


class KnowledgeFSLogicalDocumentDeletePayload(BaseModel):
    expected_revision: int = Field(ge=0, alias="expectedRevision")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSBulkDocumentDeleteItemPayload(KnowledgeFSDocumentDeletePayload):
    document_id: str = Field(min_length=1, alias="documentId")


class KnowledgeFSBulkDocumentDeletePayload(BaseModel):
    documents: list[KnowledgeFSBulkDocumentDeleteItemPayload] = Field(min_length=1, max_length=100)

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSDocumentMetadataPayload(BaseModel):
    expected_row_version: int = Field(ge=0, alias="expectedRowVersion")
    patch: dict[str, object]

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSDocumentChunkListQuery(KnowledgeFSCursorQuery):
    query: str | None = Field(default=None, min_length=1, max_length=512)


class KnowledgeFSDocumentReindexPayload(BaseModel):
    all: bool | None = None
    document_ids: list[str] | None = Field(default=None, min_length=1, max_length=100, alias="documentIds")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)

    @model_validator(mode="after")
    def validate_target(self) -> Self:
        """Exactly one target: ``all`` set to true, or a non-empty list of ids."""
        if bool(self.all) == bool(self.document_ids):
            raise ValueError("Exactly one of all=true or document_ids is required")
        return self
