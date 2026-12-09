"""Request schemas of Agent Knowledge Base sources, shared by the console and Service API routes."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fields.knowledge_fs.common import KnowledgeFSCursorQuery, KnowledgeFSExpectedRevisionPayload


class KnowledgeFSSourceDeletePayload(KnowledgeFSExpectedRevisionPayload):
    pass


class KnowledgeFSSourceListQuery(KnowledgeFSCursorQuery):
    limit: int = Field(default=50, ge=1, le=200)


class KnowledgeFSSourceConnectionListQuery(BaseModel):
    cursor: str | None = Field(default=None, min_length=1, max_length=4_096)
    limit: int = Field(default=50, ge=1, le=200)

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSSourceConnectionRefreshPayload(BaseModel):
    expected_version: int = Field(ge=1, alias="expectedVersion")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSOnlineDocumentWorkflowImportItemPayload(BaseModel):
    etag: str | None = Field(default=None, max_length=1_024)
    last_edited_time: str | None = Field(default=None, max_length=128, alias="lastEditedTime")
    name: str | None = Field(default=None, max_length=500)
    page_id: str = Field(min_length=1, max_length=1_024, alias="pageId")
    provider_item_id: str = Field(min_length=1, max_length=1_024, alias="providerItemId")
    type: str = Field(min_length=1, max_length=128)
    workspace_id: str = Field(min_length=1, max_length=1_024, alias="workspaceId")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSOnlineDriveWorkflowImportItemPayload(BaseModel):
    bucket: str | None = Field(default=None, max_length=1_024)
    etag: str | None = Field(default=None, max_length=1_024)
    id: str = Field(min_length=1, max_length=1_024)
    mime_type: str | None = Field(default=None, max_length=255, alias="mimeType")
    name: str = Field(min_length=1, max_length=500)
    provider_item_id: str = Field(min_length=1, max_length=1_024, alias="providerItemId")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSSourceEditWebsiteSelectionPayload(BaseModel):
    kind: Literal["website_crawl"]
    source_urls: list[str] = Field(min_length=1, max_length=200, alias="sourceUrls")

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)


class KnowledgeFSSourceEditOnlineDocumentSelectionPayload(BaseModel):
    items: list[KnowledgeFSOnlineDocumentWorkflowImportItemPayload] = Field(min_length=1, max_length=200)
    kind: Literal["online_document"]

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSSourceEditOnlineDriveSelectionPayload(BaseModel):
    items: list[KnowledgeFSOnlineDriveWorkflowImportItemPayload] = Field(min_length=1, max_length=200)
    kind: Literal["online_drive"]

    model_config = ConfigDict(extra="forbid")


class KnowledgeFSSyncPolicyFields(BaseModel):
    """Sync policy fields and rules shared by every endpoint that accepts a sync policy."""

    custom_interval_seconds: int | None = Field(default=None, ge=3_600, le=2_592_000, alias="customIntervalSeconds")
    enabled: bool
    mode: Literal["manual", "interval", "custom"]

    model_config = ConfigDict(extra="forbid", validate_by_alias=True, validate_by_name=True)

    @model_validator(mode="after")
    def validate_custom_interval(self) -> Self:
        if self.mode == "custom" and self.custom_interval_seconds is None:
            raise ValueError("customIntervalSeconds is required for a custom sync policy")
        if self.mode != "custom" and self.custom_interval_seconds is not None:
            raise ValueError("customIntervalSeconds is only valid for a custom sync policy")
        return self


class KnowledgeFSSourceSyncPolicyPayload(KnowledgeFSSyncPolicyFields):
    expected_revision: int = Field(ge=0, alias="expectedRevision")
    expected_source_version: int = Field(ge=1, alias="expectedSourceVersion")
