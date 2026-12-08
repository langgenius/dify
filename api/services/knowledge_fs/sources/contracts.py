"""Sources of an Agent Knowledge Base: where content comes from, how it is reached, and when it syncs.

A source points at content (a website, a connector, object storage or uploads) and imports it as
documents. A connector source reaches its provider through a source connection that holds the
credentials. A sync policy says when KnowledgeFS imports the source again.

Records hold what KnowledgeFS reported, already validated. ``SourcesGateway`` raises
``KnowledgeFSRemoteReplyInvalidError`` for a reply that does not match the operation, and the
shared KnowledgeFS remote errors when the service refuses or cannot be reached.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from domain.knowledge_fs.source_edit import ContentSelection, KnowledgeFSSourceSelectionKind
from enums.knowledge_fs import KnowledgeFSSourceStatus, KnowledgeFSSourceType, KnowledgeFSSyncPolicyMode
from services.knowledge_fs.documents.contracts import DeletionAccepted, KnowledgeFSDeletionMode, PublicFailure
from services.knowledge_fs.space_access.contracts import SpaceGrant

type SourceMetadata = dict[str, object]
type ProviderParameterValue = bool | float | str
type ConnectionSetting = bool | int | str


class KnowledgeFSSourceAuthKind(StrEnum):
    """How a source connection proves itself to its provider."""

    API_KEY = "api-key"
    ENDPOINT = "endpoint"
    OAUTH2 = "oauth2"


class KnowledgeFSSourceCapability(StrEnum):
    """What kind of content a source provider can import."""

    WEBSITE_CRAWL = "website-crawl"
    ONLINE_DOCUMENT = "online-document"
    ONLINE_DRIVE = "online-drive"


class KnowledgeFSSourceFieldType(StrEnum):
    BOOLEAN = "boolean"
    INTEGER = "integer"
    STRING = "string"


class KnowledgeFSSourceFieldFormat(StrEnum):
    """How the console asks for a string setting: hidden as a password, or as a URI."""

    PASSWORD = "password"
    URI = "uri"


class KnowledgeFSSourceConnectionStatus(StrEnum):
    PROVISIONING = "provisioning"
    ACTIVE = "active"
    EXPIRED = "expired"
    ERROR = "error"
    REVOKED = "revoked"


@dataclass(frozen=True, slots=True)
class SyncPolicySetting:
    """When a source should sync; ``custom_interval_seconds`` is set exactly when ``mode`` is ``custom``."""

    mode: KnowledgeFSSyncPolicyMode
    enabled: bool
    custom_interval_seconds: int | None


@dataclass(frozen=True, slots=True)
class SourceSyncPolicy:
    id: str
    knowledge_space_id: str
    source_id: str
    mode: KnowledgeFSSyncPolicyMode
    enabled: bool
    custom_interval_seconds: int | None
    # The source version the policy was set for, and the policy's own revision for compare-and-set.
    expected_source_version: int
    revision: int
    next_run_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SourceWorkflow:
    """A run that imports or syncs a source.

    ``failure`` and ``last_error_code`` are set only for a failed run that reported a failure.
    """

    id: str
    knowledge_space_id: str
    source_id: str | None
    kind: str
    state: str
    checkpoint: str
    cursor: str | None
    execution_attempts: int
    max_execution_attempts: int
    progress_completed: int
    progress_failed: int
    progress_skipped: int
    progress_total: int | None
    failure: PublicFailure | None
    last_error_code: str | None
    canceled_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Source:
    """A source as KnowledgeFS reports it; ``sync_workflow`` is the import an edit just started, if any."""

    id: str
    knowledge_space_id: str
    name: str
    type: KnowledgeFSSourceType
    status: KnowledgeFSSourceStatus
    uri: str
    version: int
    connection_id: str | None
    credential_configured: bool | None
    metadata: SourceMetadata
    permission_scope: tuple[str, ...]
    sync_policy: SourceSyncPolicy | None
    sync_workflow: SourceWorkflow | None
    last_synced_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SourcePage:
    data: tuple[Source, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class SourceProviderField:
    """One setting a source connection of the provider takes."""

    name: str
    type: KnowledgeFSSourceFieldType
    format: KnowledgeFSSourceFieldFormat | None
    description: str | None
    required: bool
    secret: bool


@dataclass(frozen=True, slots=True)
class SourceProvider:
    id: str
    display_name: str
    auth_kinds: tuple[KnowledgeFSSourceAuthKind, ...]
    capabilities: tuple[KnowledgeFSSourceCapability, ...]
    configuration: tuple[SourceProviderField, ...]
    available: bool
    unavailable_reason: str | None


@dataclass(frozen=True, slots=True)
class SourceProviders:
    data: tuple[SourceProvider, ...]


@dataclass(frozen=True, slots=True)
class SourceConnection:
    """A provider account a source reaches its content through; its credentials never leave KnowledgeFS."""

    id: str
    knowledge_space_id: str
    provider_id: str
    name: str
    auth_kind: KnowledgeFSSourceAuthKind
    configuration: dict[str, ConnectionSetting]
    scopes: tuple[str, ...]
    status: KnowledgeFSSourceConnectionStatus
    error_code: str | None
    expires_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SourceConnectionPage:
    data: tuple[SourceConnection, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class CredentialTest:
    """Whether the source's provider accepted its credentials.

    ``code``, ``error`` and ``failure`` are set only when it did not and KnowledgeFS said why.
    """

    valid: bool
    code: str | None
    error: str | None
    failure: PublicFailure | None


@dataclass(frozen=True, slots=True)
class NewSource:
    """A source to create; it reaches its provider through ``connection_id`` or ``credentials``, never both."""

    name: str
    type: KnowledgeFSSourceType
    uri: str
    status: KnowledgeFSSourceStatus | None
    metadata: Mapping[str, object]
    permission_scope: tuple[str, ...]
    connection_id: str | None
    credentials: Mapping[str, object] | None


@dataclass(frozen=True, slots=True)
class NewSourceConnection:
    provider_id: str
    name: str
    auth_kind: KnowledgeFSSourceAuthKind
    configuration: Mapping[str, ConnectionSetting]
    credentials: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class WebsiteSelection:
    """Website pages an edit selects, by URL."""

    source_urls: tuple[str, ...]

    @property
    def content(self) -> ContentSelection:
        return ContentSelection(kind=KnowledgeFSSourceSelectionKind.WEBSITE_CRAWL, identities=self.source_urls)


@dataclass(frozen=True, slots=True)
class OnlineDocumentItem:
    """A document of an online-document provider an edit selects."""

    provider_item_id: str
    page_id: str
    workspace_id: str
    type: str
    name: str | None
    etag: str | None
    last_edited_time: str | None


@dataclass(frozen=True, slots=True)
class OnlineDocumentSelection:
    items: tuple[OnlineDocumentItem, ...]

    @property
    def content(self) -> ContentSelection:
        return ContentSelection(
            kind=KnowledgeFSSourceSelectionKind.ONLINE_DOCUMENT,
            identities=tuple(item.provider_item_id for item in self.items),
        )


@dataclass(frozen=True, slots=True)
class OnlineDriveItem:
    """A file of an online-drive provider an edit selects."""

    provider_item_id: str
    id: str
    name: str
    bucket: str | None
    etag: str | None
    mime_type: str | None


@dataclass(frozen=True, slots=True)
class OnlineDriveSelection:
    items: tuple[OnlineDriveItem, ...]

    @property
    def content(self) -> ContentSelection:
        return ContentSelection(
            kind=KnowledgeFSSourceSelectionKind.ONLINE_DRIVE,
            identities=tuple(item.provider_item_id for item in self.items),
        )


# The content an edit selects, all of one kind.
type SourceSelection = WebsiteSelection | OnlineDocumentSelection | OnlineDriveSelection


@dataclass(frozen=True, slots=True)
class ContentReselection:
    """A selection of content together with the sync policy the source keeps afterwards."""

    selection: SourceSelection
    sync_policy: SyncPolicySetting


@dataclass(frozen=True, slots=True)
class SourceEdit:
    """An edit of a source; ``None`` leaves a field as it is.

    ``content`` selects what the source imports, ``sync_policy`` alone changes only when it syncs;
    at most one of them is set. ``expected_version`` refuses the edit once the source moved past it.
    """

    expected_version: int | None
    name: str | None
    uri: str | None
    status: KnowledgeFSSourceStatus | None
    metadata: Mapping[str, object] | None
    provider_parameters: Mapping[str, ProviderParameterValue] | None
    sync_after_update: bool | None
    sync_policy: SyncPolicySetting | None
    content: ContentReselection | None


@dataclass(frozen=True, slots=True)
class SourceUpdate:
    """The fields one update of a source sends; ``None`` leaves a field as it is.

    ``expected_policy_revision`` updates the sync policy in the same step, refused once the policy
    moved past it; ``0`` expects no policy yet.
    """

    expected_version: int | None
    metadata: Mapping[str, object | None] | None
    name: str | None
    provider_parameters: Mapping[str, ProviderParameterValue] | None
    sync_after_update: bool | None
    sync_policy: SyncPolicySetting | None
    status: KnowledgeFSSourceStatus | None
    uri: str | None
    expected_policy_revision: int | None


@dataclass(frozen=True, slots=True)
class ImportedSourceUpdate:
    """The source fields a new import applies together with the import, refused past ``expected_version``."""

    expected_version: int
    metadata: Mapping[str, object | None] | None
    name: str | None
    provider_parameters: Mapping[str, ProviderParameterValue] | None
    status: KnowledgeFSSourceStatus | None
    uri: str | None


@dataclass(frozen=True, slots=True)
class SyncPolicyChange:
    """A new sync policy, refused once the policy or the source moved past the expected revisions."""

    setting: SyncPolicySetting
    expected_revision: int
    expected_source_version: int


class SourcesGateway(Protocol):
    """Source operations of KnowledgeFS, each run under the grant issued for it.

    ``idempotency_key`` makes a deletion or a sync safe to send again: KnowledgeFS answers a
    repeated key with the first one.
    """

    def list_source_providers(self, *, grant: SpaceGrant) -> SourceProviders: ...

    def list_source_connections(self, *, grant: SpaceGrant, cursor: str | None, limit: int) -> SourceConnectionPage: ...

    def create_source_connection(self, *, grant: SpaceGrant, connection: NewSourceConnection) -> SourceConnection: ...

    def refresh_source_connection(
        self, *, grant: SpaceGrant, connection_id: str, expected_version: int
    ) -> SourceConnection: ...

    def list_sources(self, *, grant: SpaceGrant, cursor: str | None, limit: int) -> SourcePage: ...

    def create_source(self, *, grant: SpaceGrant, source: NewSource) -> Source: ...

    def get_source(self, *, grant: SpaceGrant, source_id: str) -> Source: ...

    def update_source(self, *, grant: SpaceGrant, source_id: str, update: SourceUpdate) -> Source: ...

    def delete_source(
        self,
        *,
        grant: SpaceGrant,
        source_id: str,
        expected_revision: int,
        documents: KnowledgeFSDeletionMode,
        idempotency_key: str,
    ) -> DeletionAccepted: ...

    def test_source(self, *, grant: SpaceGrant, source_id: str) -> CredentialTest: ...

    def sync_source(self, *, grant: SpaceGrant, source_id: str, idempotency_key: str) -> SourceWorkflow: ...

    def get_sync_policy(self, *, grant: SpaceGrant, source_id: str) -> SourceSyncPolicy: ...

    def find_sync_policy_revision(self, *, grant: SpaceGrant, source_id: str) -> int | None:
        """The revision of the source's sync policy; ``None`` when KnowledgeFS has none for the source."""
        ...

    def update_sync_policy(
        self, *, grant: SpaceGrant, source_id: str, change: SyncPolicyChange
    ) -> SourceSyncPolicy: ...


class SourceReimports(Protocol):
    """Starts a new import of a source whose edit changed what it imports."""

    def start(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        source_id: str,
        content: ContentReselection,
        source_update: ImportedSourceUpdate,
        idempotency_key: str,
    ) -> SourceWorkflow:
        """Start importing ``content`` into the source, applying ``source_update`` in the same step.

        Hands the run to the background task that finishes imports, and returns the run. Raises
        the shared KnowledgeFS errors when the import is refused, and ``KnowledgeFSRemoteReplyInvalidError``
        when its reply does not match.
        """
        ...
