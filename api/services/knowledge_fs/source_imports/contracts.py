"""Importing content into a source: crawls, provider items, pages and files, and the runs that import them.

An import runs as a source workflow. A website crawl may first run as a preview whose pages are
then selected; online documents and online drive files are imported by provider item. An import
started from the console is committed asynchronously: the source is marked as syncing with a
pending import marker, and a background task finishes it once the run ends.

Records hold what KnowledgeFS reported, already validated. ``SourceImportsGateway`` raises
``KnowledgeFSRemoteReplyInvalidError`` for a reply that does not match the operation, and the
shared KnowledgeFS remote errors when the service refuses or cannot be reached.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from domain.knowledge_fs.source_import_markers import ImportMarker, LastImportMarker
from enums.knowledge_fs import KnowledgeFSSourceStatus
from services.knowledge_fs.documents.contracts import PublicFailure
from services.knowledge_fs.sources.contracts import (
    ImportedSourceUpdate,
    OnlineDocumentItem,
    OnlineDriveItem,
    SourceWorkflow,
    SyncPolicySetting,
)
from services.knowledge_fs.space_access.contracts import SpaceGrant


class KnowledgeFSSourceWorkflowState(StrEnum):
    """The run states the import use cases branch on; KnowledgeFS reports others too."""

    QUEUED = "queued"
    RUNNING = "running"
    CRAWLING = "crawling"
    IMPORTING = "importing"
    SYNCING = "syncing"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class PreviewPage:
    page_id: str
    source_url: str
    title: str | None
    description: str | None
    etag: str | None


@dataclass(frozen=True, slots=True)
class PreviewPagePage:
    data: tuple[PreviewPage, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class SourcePageEntry:
    page_id: str
    page_name: str
    type: str
    parent_id: str | None
    has_children: bool | None
    last_edited_time: str | None


@dataclass(frozen=True, slots=True)
class SourceWorkspacePages:
    pages: tuple[SourcePageEntry, ...]
    total: int | None
    workspace_id: str | None
    workspace_name: str | None


@dataclass(frozen=True, slots=True)
class SourcePages:
    workspaces: tuple[SourceWorkspacePages, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class SourceFile:
    id: str
    name: str
    size: float | None
    type: str


@dataclass(frozen=True, slots=True)
class SourceFileBucket:
    bucket: str | None
    continuation_token: str | None
    files: tuple[SourceFile, ...]
    is_truncated: bool | None


@dataclass(frozen=True, slots=True)
class SourceFileFilter:
    """Which files of an online-drive source to list; a ``None`` filter is left out."""

    bucket: str | None = None
    prefix: str | None = None
    continuation_token: str | None = None
    max_keys: int | None = None


@dataclass(frozen=True, slots=True)
class SourceFiles:
    buckets: tuple[SourceFileBucket, ...]


@dataclass(frozen=True, slots=True)
class ImportedDocument:
    document_asset_id: str
    filename: str


@dataclass(frozen=True, slots=True)
class ImportFailure:
    """A document that could not be imported; ``code`` and ``error`` follow ``failure`` when it is set."""

    code: str
    error: str
    failure: PublicFailure | None
    filename: str


@dataclass(frozen=True, slots=True)
class ImportOutcome:
    documents: tuple[ImportedDocument, ...]
    failed: tuple[ImportFailure, ...]
    skipped: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SourceImportState:
    """What the import commit reads of a source: its version, status and import markers.

    Each marker is the one the source holds, whichever run it names; ``None`` when the source holds
    none, or holds something that is not a marker. ``initial_import`` is set only for a website
    source created with a first crawl.
    """

    id: str
    version: int
    status: KnowledgeFSSourceStatus
    pending_import: ImportMarker | None
    last_import: LastImportMarker | None
    initial_import: ImportMarker | None


@dataclass(frozen=True, slots=True)
class ImportPending:
    """Mark the source with ``marker`` as its pending import; the other markers stay."""

    marker: ImportMarker


@dataclass(frozen=True, slots=True)
class ImportEnded:
    """Record ``marker`` as the source's last import and remove its pending import."""

    marker: LastImportMarker


@dataclass(frozen=True, slots=True)
class ImportResumed:
    """Mark the source with ``marker`` as its pending import and remove its last and initial imports."""

    marker: ImportMarker


type ImportStateChange = ImportPending | ImportEnded | ImportResumed


@dataclass(frozen=True, slots=True)
class CrawledPage:
    """A page a client crawled itself and sends with a website import."""

    source_url: str
    content: str
    title: str | None
    description: str | None


@dataclass(frozen=True, slots=True)
class AtomicSourceUpdate:
    """Source fields and the sync policy an import applies in the same step as it starts."""

    source: ImportedSourceUpdate
    sync_policy: SyncPolicySetting


@dataclass(frozen=True, slots=True)
class WebsiteCrawlImport:
    """Website pages to import by URL; ``pages`` carries their content when the client crawled them."""

    source_urls: tuple[str, ...]
    pages: tuple[CrawledPage, ...] | None
    replace_existing_selection: bool
    atomic_update: AtomicSourceUpdate | None


@dataclass(frozen=True, slots=True)
class OnlineDocumentImport:
    items: tuple[OnlineDocumentItem, ...]
    atomic_update: AtomicSourceUpdate | None


@dataclass(frozen=True, slots=True)
class OnlineDriveImport:
    items: tuple[OnlineDriveItem, ...]
    atomic_update: AtomicSourceUpdate | None


# A durable import of provider items, run as a source workflow.
type ProviderItemsImport = OnlineDocumentImport | OnlineDriveImport


@dataclass(frozen=True, slots=True)
class PreviewSelectionCommit:
    """Pages selected from a crawl preview run, imported by that run."""

    preview_workflow_id: str
    page_ids: tuple[str, ...]
    sync_policy: SyncPolicySetting


@dataclass(frozen=True, slots=True)
class WebsiteCommit:
    source_urls: tuple[str, ...]
    sync_policy: SyncPolicySetting


@dataclass(frozen=True, slots=True)
class OnlineDocumentCommit:
    items: tuple[OnlineDocumentItem, ...]
    sync_policy: SyncPolicySetting


@dataclass(frozen=True, slots=True)
class OnlineDriveCommit:
    items: tuple[OnlineDriveItem, ...]
    sync_policy: SyncPolicySetting


# An import the console commits asynchronously, with the sync policy the source takes once it completes.
type ImportCommit = PreviewSelectionCommit | WebsiteCommit | OnlineDocumentCommit | OnlineDriveCommit

# The commits a source edit can start: an edit reselects content but never a crawl preview.
type ReselectionCommit = WebsiteCommit | OnlineDocumentCommit | OnlineDriveCommit


@dataclass(frozen=True, slots=True)
class SourcePageSelection:
    page_id: str
    type: str
    workspace_id: str
    name: str | None
    last_edited_time: str | None


@dataclass(frozen=True, slots=True)
class SourceFileSelection:
    id: str
    name: str
    bucket: str | None
    mime_type: str | None


class SourceImportsGateway(Protocol):
    """Import operations of KnowledgeFS, each run under the grant issued for it.

    ``idempotency_key`` makes an import safe to send again: KnowledgeFS answers a repeated key
    with the first one.
    """

    def preview_crawl(self, *, grant: SpaceGrant, source_id: str, idempotency_key: str) -> SourceWorkflow: ...

    def import_website_crawl(
        self, *, grant: SpaceGrant, source_id: str, crawl: WebsiteCrawlImport, idempotency_key: str
    ) -> SourceWorkflow: ...

    def import_provider_items(
        self, *, grant: SpaceGrant, source_id: str, items: ProviderItemsImport, idempotency_key: str
    ) -> SourceWorkflow: ...

    def get_workflow(self, *, grant: SpaceGrant, run_id: str) -> SourceWorkflow: ...

    def cancel_workflow(self, *, grant: SpaceGrant, run_id: str, reason: str | None) -> SourceWorkflow: ...

    def retry_workflow(self, *, grant: SpaceGrant, run_id: str) -> SourceWorkflow: ...

    def list_preview_pages(
        self, *, grant: SpaceGrant, run_id: str, cursor: str | None, limit: int
    ) -> PreviewPagePage: ...

    def select_preview_pages(
        self, *, grant: SpaceGrant, run_id: str, page_ids: tuple[str, ...], idempotency_key: str
    ) -> SourceWorkflow: ...

    def list_pages(
        self,
        *,
        grant: SpaceGrant,
        source_id: str,
        cursor: str | None,
        limit: int,
        parent_id: str | None,
        tree_view: bool,
    ) -> SourcePages: ...

    def import_pages(
        self, *, grant: SpaceGrant, source_id: str, pages: tuple[SourcePageSelection, ...]
    ) -> ImportOutcome: ...

    def list_files(self, *, grant: SpaceGrant, source_id: str, file_filter: SourceFileFilter) -> SourceFiles: ...

    def import_files(
        self, *, grant: SpaceGrant, source_id: str, files: tuple[SourceFileSelection, ...]
    ) -> ImportOutcome: ...

    def read_import_state(self, *, grant: SpaceGrant, source_id: str) -> SourceImportState: ...

    def write_import_state(
        self,
        *,
        grant: SpaceGrant,
        source_id: str,
        expected_version: int,
        change: ImportStateChange,
        status: KnowledgeFSSourceStatus,
    ) -> SourceImportState:
        """Apply ``change`` to the source's markers, clear its preview flag and set its status.

        Raises ``SourceStateConflictError`` when the source is no longer at ``expected_version``.
        """
        ...

    def find_sync_policy_revision(self, *, grant: SpaceGrant, source_id: str) -> int | None:
        """The revision of the source's sync policy; ``None`` when KnowledgeFS has none for the source."""
        ...

    def replace_sync_policy(
        self,
        *,
        grant: SpaceGrant,
        source_id: str,
        setting: SyncPolicySetting,
        expected_revision: int,
        expected_source_version: int,
    ) -> None: ...


class ImportFinisher(Protocol):
    """Hands a committed import to the background task that finishes it once its run ends."""

    def finish_later(
        self, *, workspace_id: str, account_id: str, control_space_id: str, source_id: str, workflow_id: str
    ) -> None: ...
