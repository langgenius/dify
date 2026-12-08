"""Sources over the remote KnowledgeFS service."""

from collections.abc import Mapping
from datetime import datetime
from typing import Self

from pydantic import (
    AliasChoices,
    Field,
    JsonValue,
    TypeAdapter,
    model_validator,
)

from services.knowledge_fs.documents.adapters import read_deletion_accepted
from services.knowledge_fs.documents.contracts import DeletionAccepted, KnowledgeFSDeletionMode
from services.knowledge_fs.errors import KnowledgeFSProductResourceNotFoundError
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.remote_replies import KnowledgeFSReply, read_reply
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
    SyncPolicySetting,
    WebsiteSelection,
)
from services.knowledge_fs.sources.replies import SourceReply, read_source, read_source_workflow, read_sync_policy
from services.knowledge_fs.space_access.contracts import SpaceGrant

_IDEMPOTENCY_HEADER = "Idempotency-Key"


def _items_or_data() -> AliasChoices:
    return AliasChoices("data", "items")


class _SourcePageReply(KnowledgeFSReply):
    data: list[SourceReply] = Field(validation_alias=_items_or_data())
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
    data: list[_ProviderReply] = Field(validation_alias=_items_or_data())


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
    data: list[_ConnectionReply] = Field(validation_alias=_items_or_data())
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
_JSON_OBJECT = TypeAdapter(dict[str, object])


def _read[RecordT](reply: type[KnowledgeFSReply], record: TypeAdapter[RecordT], body: JsonValue) -> RecordT:
    return read_reply(reply, record, body, subject="sources")


def _query(*items: tuple[str, str | int | None]) -> tuple[tuple[str, str], ...]:
    """Query parameters in the given order, without the ones the caller left unset."""
    return tuple((name, str(value)) for name, value in items if value is not None)


def _idempotency(key: str) -> tuple[tuple[str, str], ...]:
    return ((_IDEMPOTENCY_HEADER, key),)


def _source_path(source_id: str) -> tuple[tuple[str, str], ...]:
    return (("sourceId", source_id),)


def _present(*items: tuple[str, JsonValue | None]) -> dict[str, JsonValue]:
    """A request body of the given fields in order, without the ones left unset."""
    return {name: value for name, value in items if value is not None}


def _json_object(value: Mapping[str, object] | None) -> JsonValue | None:
    return None if value is None else _JSON_OBJECT.dump_python(dict(value), mode="json")


def _sync_policy_body(setting: SyncPolicySetting) -> dict[str, JsonValue]:
    return _present(
        ("customIntervalSeconds", setting.custom_interval_seconds),
        ("enabled", setting.enabled),
        ("mode", setting.mode.value),
    )


class RemoteSourcesGateway:
    """Request bodies keep the key order KnowledgeFS has always received."""

    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def list_source_providers(self, *, grant: SpaceGrant) -> SourceProviders:
        return _read(_ProvidersReply, _PROVIDERS, self._remote.json(grant=grant))

    def list_source_connections(self, *, grant: SpaceGrant, cursor: str | None, limit: int) -> SourceConnectionPage:
        reply = self._remote.json(grant=grant, query=_query(("limit", limit), ("cursor", cursor or None)))
        return _read(_ConnectionPageReply, _CONNECTION_PAGE, reply)

    def create_source_connection(self, *, grant: SpaceGrant, connection: NewSourceConnection) -> SourceConnection:
        body = {
            "authKind": connection.auth_kind.value,
            "configuration": _json_object(connection.configuration),
            "credentials": _json_object(connection.credentials),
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
        reply = self._remote.json(grant=grant, query=_query(("cursor", cursor or None), ("limit", limit)))
        return _read(_SourcePageReply, _SOURCE_PAGE, reply)

    def create_source(self, *, grant: SpaceGrant, source: NewSource) -> Source:
        body = _present(
            ("connectionId", source.connection_id),
            ("credentials", _json_object(source.credentials)),
            ("metadata", _json_object(source.metadata)),
            ("name", source.name),
            ("permissionScope", list(source.permission_scope)),
            ("status", None if source.status is None else source.status.value),
            ("type", source.type.value),
            ("uri", source.uri),
        )
        return read_source(self._remote.json(grant=grant, payload=body))

    def get_source(self, *, grant: SpaceGrant, source_id: str) -> Source:
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id))
        return read_source(reply)

    def update_source(self, *, grant: SpaceGrant, source_id: str, update: SourceUpdate) -> Source:
        body = _present(
            ("expectedVersion", update.expected_version),
            ("metadata", _json_object(update.metadata)),
            ("name", update.name),
            ("providerParameters", _json_object(update.provider_parameters)),
            ("syncAfterUpdate", update.sync_after_update),
            ("syncPolicy", None if update.sync_policy is None else _sync_policy_body(update.sync_policy)),
            ("status", None if update.status is None else update.status.value),
            ("uri", update.uri),
            ("expectedPolicyRevision", update.expected_policy_revision),
        )
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id), payload=body)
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
            path_parameters=_source_path(source_id),
            payload={"expectedRevision": expected_revision},
            query=(("documents", documents.value),),
            headers=_idempotency(idempotency_key),
        )
        return read_deletion_accepted(reply)

    def test_source(self, *, grant: SpaceGrant, source_id: str) -> CredentialTest:
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id))
        return _read(_CredentialTestReply, _CREDENTIAL_TEST, reply)

    def sync_source(self, *, grant: SpaceGrant, source_id: str, idempotency_key: str) -> SourceWorkflow:
        reply = self._remote.json(
            grant=grant, path_parameters=_source_path(source_id), headers=_idempotency(idempotency_key)
        )
        return read_source_workflow(reply)

    def get_sync_policy(self, *, grant: SpaceGrant, source_id: str) -> SourceSyncPolicy:
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id))
        return read_sync_policy(reply)

    def find_sync_policy_revision(self, *, grant: SpaceGrant, source_id: str) -> int | None:
        try:
            return self.get_sync_policy(grant=grant, source_id=source_id).revision
        except KnowledgeFSProductResourceNotFoundError:
            return None

    def update_sync_policy(self, *, grant: SpaceGrant, source_id: str, change: SyncPolicyChange) -> SourceSyncPolicy:
        body = {
            **_sync_policy_body(change.setting),
            "expectedRevision": change.expected_revision,
            "expectedSourceVersion": change.expected_source_version,
        }
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id), payload=body)
        return read_sync_policy(reply)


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
