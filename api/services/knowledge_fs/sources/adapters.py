"""Sources over the remote KnowledgeFS service."""

from datetime import datetime
from typing import Self

from pydantic import Field, TypeAdapter, model_validator

from services.knowledge_fs.documents.adapters import read_deletion_accepted
from services.knowledge_fs.documents.contracts import DeletionAccepted, KnowledgeFSDeletionMode
from services.knowledge_fs.errors import KnowledgeFSProductResourceNotFoundError
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls, compact_body, compact_query, json_object
from services.knowledge_fs.remote_replies import ITEMS_OR_DATA, KnowledgeFSReply, ReplyReader
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicErrorCode, KnowledgeFSPublicFailureResponse
from services.knowledge_fs.source_imports.application import SourceImportsService
from services.knowledge_fs.source_imports.contracts import (
    OnlineDocumentCommit,
    OnlineDriveCommit,
    ReselectionCommit,
    WebsiteCommit,
)
from services.knowledge_fs.sources.contracts import (
    ContentReselection,
    CredentialTest,
    ImportedSourceUpdate,
    KnowledgeFSSourceAuthKind,
    KnowledgeFSSourceCapability,
    KnowledgeFSSourceConnectionStatus,
    KnowledgeFSSourceFieldFormat,
    KnowledgeFSSourceFieldType,
    NewSource,
    NewSourceConnection,
    OnlineDocumentSelection,
    OnlineDriveSelection,
    Source,
    SourceConnection,
    SourceConnectionPage,
    SourcePage,
    SourceProviders,
    SourceSyncPolicy,
    SourceUpdate,
    SourceWorkflow,
    SyncPolicyChange,
    WebsiteSelection,
)
from services.knowledge_fs.sources.replies import SourceReply, read_source, read_source_workflow, read_sync_policy
from services.knowledge_fs.sources.request_bodies import source_path, sync_policy_body
from services.knowledge_fs.space_access.contracts import SpaceGrant


class _SourcePageReply(KnowledgeFSReply):
    data: list[SourceReply] = Field(validation_alias=ITEMS_OR_DATA)
    next_cursor: str | None = None


class _ProviderFieldReply(KnowledgeFSReply):
    description: str | None = None
    format: KnowledgeFSSourceFieldFormat | None = None
    name: str
    required: bool
    secret: bool
    type: KnowledgeFSSourceFieldType


class _ProviderReply(KnowledgeFSReply):
    auth_kinds: list[KnowledgeFSSourceAuthKind]
    available: bool
    capabilities: list[KnowledgeFSSourceCapability]
    configuration: list[_ProviderFieldReply]
    display_name: str
    id: str
    unavailable_reason: str | None = None


class _ProvidersReply(KnowledgeFSReply):
    data: list[_ProviderReply] = Field(validation_alias=ITEMS_OR_DATA)


class _ConnectionReply(KnowledgeFSReply):
    auth_kind: KnowledgeFSSourceAuthKind
    configuration: dict[str, bool | int | str]
    created_at: datetime
    error_code: str | None = None
    expires_at: datetime | None = None
    id: str
    knowledge_space_id: str
    name: str
    provider_id: str
    scopes: list[str]
    status: KnowledgeFSSourceConnectionStatus
    updated_at: datetime
    version: int = Field(ge=1)


class _ConnectionPageReply(KnowledgeFSReply):
    data: list[_ConnectionReply] = Field(validation_alias=ITEMS_OR_DATA)
    next_cursor: str | None = None


class _CredentialTestReply(KnowledgeFSReply):
    code: KnowledgeFSPublicErrorCode | None = None
    error: str | None = None
    failure: KnowledgeFSPublicFailureResponse | None = None
    valid: bool

    @model_validator(mode="after")
    def show_failure_of_refused_test(self) -> Self:
        # Only a refused test shows why, and then as KnowledgeFS's public failure says.
        if not self.valid and self.failure is not None:
            self.code = self.failure.code
            self.error = self.failure.message
        else:
            self.code = None
            self.error = None
            self.failure = None
        return self


_SOURCE_PAGE = TypeAdapter(SourcePage)
_PROVIDERS = TypeAdapter(SourceProviders)
_CONNECTION = TypeAdapter(SourceConnection)
_CONNECTION_PAGE = TypeAdapter(SourceConnectionPage)
_CREDENTIAL_TEST = TypeAdapter(CredentialTest)


_read = ReplyReader("sources")


class RemoteSourcesGateway:
    """Request bodies keep the key order KnowledgeFS has always received."""

    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def list_source_providers(self, *, grant: SpaceGrant) -> SourceProviders:
        return _read(_ProvidersReply, _PROVIDERS, self._remote.json(grant=grant))

    def list_source_connections(self, *, grant: SpaceGrant, cursor: str | None, limit: int) -> SourceConnectionPage:
        reply = self._remote.json(grant=grant, query=compact_query(("limit", limit), ("cursor", cursor or None)))
        return _read(_ConnectionPageReply, _CONNECTION_PAGE, reply)

    def create_source_connection(self, *, grant: SpaceGrant, connection: NewSourceConnection) -> SourceConnection:
        body = {
            "authKind": connection.auth_kind.value,
            "configuration": json_object(connection.configuration),
            "credentials": json_object(connection.credentials),
            "name": connection.name,
            "providerId": connection.provider_id,
        }
        return _read(_ConnectionReply, _CONNECTION, self._remote.json(grant=grant, payload=body))

    def refresh_source_connection(
        self, *, grant: SpaceGrant, connection_id: str, expected_version: int
    ) -> SourceConnection:
        reply = self._remote.json(
            grant=grant,
            payload={"expectedVersion": expected_version},
            path_parameters=(("connectionId", connection_id),),
        )
        return _read(_ConnectionReply, _CONNECTION, reply)

    def list_sources(self, *, grant: SpaceGrant, cursor: str | None, limit: int) -> SourcePage:
        reply = self._remote.json(grant=grant, query=compact_query(("cursor", cursor or None), ("limit", limit)))
        return _read(_SourcePageReply, _SOURCE_PAGE, reply)

    def create_source(self, *, grant: SpaceGrant, source: NewSource) -> Source:
        body = compact_body(
            ("connectionId", source.connection_id),
            ("credentials", json_object(source.credentials)),
            ("metadata", json_object(source.metadata)),
            ("name", source.name),
            ("permissionScope", list(source.permission_scope)),
            ("status", None if source.status is None else source.status.value),
            ("type", source.type.value),
            ("uri", source.uri),
        )
        return read_source(self._remote.json(grant=grant, payload=body))

    def get_source(self, *, grant: SpaceGrant, source_id: str) -> Source:
        reply = self._remote.json(grant=grant, path_parameters=source_path(source_id))
        return read_source(reply)

    def update_source(self, *, grant: SpaceGrant, source_id: str, update: SourceUpdate) -> Source:
        body = compact_body(
            ("expectedVersion", update.expected_version),
            ("metadata", json_object(update.metadata)),
            ("name", update.name),
            ("providerParameters", json_object(update.provider_parameters)),
            ("syncAfterUpdate", update.sync_after_update),
            ("syncPolicy", None if update.sync_policy is None else sync_policy_body(update.sync_policy)),
            ("status", None if update.status is None else update.status.value),
            ("uri", update.uri),
            ("expectedPolicyRevision", update.expected_policy_revision),
        )
        reply = self._remote.json(grant=grant, path_parameters=source_path(source_id), payload=body)
        return read_source(reply)

    def delete_source(
        self,
        *,
        grant: SpaceGrant,
        source_id: str,
        expected_revision: int,
        documents: KnowledgeFSDeletionMode,
        idempotency_key: str,
    ) -> DeletionAccepted:
        reply = self._remote.json(
            grant=grant,
            path_parameters=source_path(source_id),
            payload={"expectedRevision": expected_revision},
            query=(("documents", documents.value),),
            idempotency_key=idempotency_key,
        )
        return read_deletion_accepted(reply)

    def test_source(self, *, grant: SpaceGrant, source_id: str) -> CredentialTest:
        reply = self._remote.json(grant=grant, path_parameters=source_path(source_id))
        return _read(_CredentialTestReply, _CREDENTIAL_TEST, reply)

    def sync_source(self, *, grant: SpaceGrant, source_id: str, idempotency_key: str) -> SourceWorkflow:
        reply = self._remote.json(grant=grant, path_parameters=source_path(source_id), idempotency_key=idempotency_key)
        return read_source_workflow(reply)

    def get_sync_policy(self, *, grant: SpaceGrant, source_id: str) -> SourceSyncPolicy:
        reply = self._remote.json(grant=grant, path_parameters=source_path(source_id))
        return read_sync_policy(reply)

    def update_sync_policy(self, *, grant: SpaceGrant, source_id: str, change: SyncPolicyChange) -> SourceSyncPolicy:
        body = {
            **sync_policy_body(change.setting),
            "expectedRevision": change.expected_revision,
            "expectedSourceVersion": change.expected_source_version,
        }
        reply = self._remote.json(grant=grant, path_parameters=source_path(source_id), payload=body)
        return read_sync_policy(reply)


class RemoteSyncPolicyRevisions:
    """Reads a source's sync policy revision from KnowledgeFS."""

    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def current(self, *, grant: SpaceGrant, source_id: str) -> int:
        try:
            reply = self._remote.json(grant=grant, path_parameters=source_path(source_id))
        except KnowledgeFSProductResourceNotFoundError:
            return 0
        return read_sync_policy(reply).revision


class SourceImportReimports:
    """Starts a source's new import through the source import use cases, which commit and finish it."""

    def __init__(self, *, source_imports: SourceImportsService) -> None:
        self._source_imports = source_imports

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
        return self._source_imports.reimport(
            workspace_id=workspace_id,
            account_id=account_id,
            control_space_id=control_space_id,
            source_id=source_id,
            commit=_reselection_commit(content),
            source_update=source_update,
            idempotency_key=idempotency_key,
        )


def _reselection_commit(content: ContentReselection) -> ReselectionCommit:
    selection = content.selection
    match selection:
        case WebsiteSelection():
            return WebsiteCommit(source_urls=selection.source_urls, sync_policy=content.sync_policy)
        case OnlineDocumentSelection():
            return OnlineDocumentCommit(items=selection.items, sync_policy=content.sync_policy)
        case OnlineDriveSelection():
            return OnlineDriveCommit(items=selection.items, sync_policy=content.sync_policy)
