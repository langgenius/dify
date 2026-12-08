"""Previews of a datasource for the first source of a new knowledge base.

Online documents and drives are listed right away through the datasource plugin. A website is crawled
by KnowledgeFS as a preview job of the workspace; the new knowledge base later imports the chosen pages.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from services.knowledge_fs.space_access.contracts import SpaceGrant

# The validated preview request (credential, datasource, plugin, provider, parameters), kept as sent.
type DatasourceSelection = Mapping[str, object]


class KnowledgeFSSourcePreviewKind(StrEnum):
    ONLINE_DOCUMENT = "online_document"
    ONLINE_DRIVE = "online_drive"
    WEBSITE_CRAWL = "website_crawl"


class KnowledgeFSPreviewJobStatus(StrEnum):
    """A website preview job as the console shows it."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class KnowledgeFSNamespacePreviewState(StrEnum):
    """A website preview job as KnowledgeFS reports it; ``consumed`` means a knowledge base imported it."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"
    CONSUMED = "consumed"

    @property
    def console_status(self) -> KnowledgeFSPreviewJobStatus:
        match self:
            case KnowledgeFSNamespacePreviewState.QUEUED:
                return KnowledgeFSPreviewJobStatus.PENDING
            case KnowledgeFSNamespacePreviewState.CONSUMED:
                return KnowledgeFSPreviewJobStatus.COMPLETED
            case _:
                return KnowledgeFSPreviewJobStatus(self.value)

    @property
    def has_pages(self) -> bool:
        return self in {KnowledgeFSNamespacePreviewState.COMPLETED, KnowledgeFSNamespacePreviewState.CONSUMED}


@dataclass(frozen=True, slots=True)
class PreviewPage:
    source_url: str
    page_id: str | None = None
    title: str | None = None
    description: str | None = None


@dataclass(frozen=True, slots=True)
class PreviewDocument:
    name: str
    page_id: str
    provider_item_id: str
    type: str
    workspace_id: str
    has_children: bool | None = None
    last_edited_time: str | None = None
    parent_id: str | None = None
    workspace_name: str | None = None


@dataclass(frozen=True, slots=True)
class PreviewFile:
    id: str
    name: str
    provider_item_id: str
    size: int
    type: str
    bucket: str | None = None
    mime_type: str | None = None


@dataclass(frozen=True, slots=True)
class SourcePreview:
    kind: KnowledgeFSSourcePreviewKind
    configuration_fingerprint: str | None = None
    documents: tuple[PreviewDocument, ...] = ()
    files: tuple[PreviewFile, ...] = ()
    pages: tuple[PreviewPage, ...] = ()
    next_cursor: str | None = None
    next_page_parameters: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class WebsitePreviewRequest:
    credential_id: str
    datasource: str
    plugin_id: str
    provider: str
    parameters: Mapping[str, object]
    configuration_fingerprint: str


@dataclass(frozen=True, slots=True)
class PreviewJob:
    job_id: str
    state: KnowledgeFSNamespacePreviewState
    configuration_fingerprint: str
    pages: tuple[PreviewPage, ...]


@dataclass(frozen=True, slots=True)
class PreviewJobView:
    """A preview job for the console: crawled pages only once the crawl is done."""

    job_id: str
    status: KnowledgeFSPreviewJobStatus
    result: SourcePreview | None = None


class DatasourcePreviews(Protocol):
    def require_visible_credential(
        self, *, workspace_id: str, account_id: str, selection: DatasourceSelection
    ) -> None: ...

    def preview(self, *, workspace_id: str, account_id: str, selection: DatasourceSelection) -> SourcePreview: ...


class PreviewJobsGateway(Protocol):
    def create(self, *, grant: SpaceGrant, request: WebsitePreviewRequest, root_url: str) -> str: ...

    def get(self, *, grant: SpaceGrant, job_id: str) -> PreviewJob: ...

    def cancel(self, *, grant: SpaceGrant, job_id: str) -> PreviewJob: ...
