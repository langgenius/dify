"""Sources over the remote KnowledgeFS service."""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Self

from pydantic import (
    AliasChoices,
    AliasGenerator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from pydantic.alias_generators import to_camel

from enums.knowledge_fs import KnowledgeFSSourceStatus, KnowledgeFSSourceType, KnowledgeFSSyncPolicyMode
from services.knowledge_fs.data_facade import KnowledgeFSDataFacade
from services.knowledge_fs.documents.adapters import read_deletion_accepted
from services.knowledge_fs.documents.contracts import DeletionAccepted, KnowledgeFSDeletionMode
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSProductResourceNotFoundError,
    KnowledgeFSRemoteReplyInvalidError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.product_dto import (
    KnowledgeFSAsyncOnlineDocumentImportPayload,
    KnowledgeFSAsyncOnlineDriveImportPayload,
    KnowledgeFSAsyncSourceImport,
    KnowledgeFSAsyncWebsiteCrawlImportPayload,
    KnowledgeFSDeferredSyncPolicyPayload,
    KnowledgeFSOnlineDocumentWorkflowImportItemPayload,
    KnowledgeFSOnlineDriveWorkflowImportItemPayload,
    KnowledgeFSSourceImportConfigurationPayload,
)
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicErrorCode, KnowledgeFSPublicFailureResponse
from services.knowledge_fs.source_import_commit_service import commit_source_import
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
from services.knowledge_fs.sources.errors import SourceReimportInvalidError
from services.knowledge_fs.space_access.contracts import SpaceGrant

_IDEMPOTENCY_HEADER = "Idempotency-Key"
_FAILED_WORKFLOW_STATE = "failed"


def _either_spelling(name: str) -> AliasChoices:
    # KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    return AliasChoices(name, to_camel(name))


def _items_or_data() -> AliasChoices:
    return AliasChoices("data", "items")


class _Reply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=AliasGenerator(validation_alias=_either_spelling), extra="ignore")


class _SyncPolicyReply(_Reply):
    created_at: datetime
    custom_interval_seconds: int | None = None
    enabled: bool
    expected_source_version: int = Field(ge=1)
    id: str
    knowledge_space_id: str
    mode: KnowledgeFSSyncPolicyMode
    next_run_at: datetime | None = None
    revision: int = Field(ge=1)
    source_id: str
    updated_at: datetime


class _WorkflowReply(_Reply):
    canceled_at: datetime | None = None
    checkpoint: str
    completed_at: datetime | None = None
    created_at: datetime
    cursor: str | None = None
    execution_attempts: int = Field(ge=0)
    failure: KnowledgeFSPublicFailureResponse | None = None
    id: str
    knowledge_space_id: str
    kind: str
    last_error_code: KnowledgeFSPublicErrorCode | None = None
    max_execution_attempts: int = Field(ge=1)
    progress_completed: int = Field(ge=0)
    progress_failed: int = Field(ge=0)
    progress_skipped: int = Field(ge=0)
    progress_total: int | None = Field(default=None, ge=0)
    source_id: str | None = None
    state: str
    updated_at: datetime

    @model_validator(mode="after")
    def show_failure_of_failed_run(self) -> Self:
        # Only a failed run shows its failure, and its error code is the failure's.
        if self.state == _FAILED_WORKFLOW_STATE and self.failure is not None:
            self.last_error_code = self.failure.code
        else:
            self.failure = None
            self.last_error_code = None
        return self


class _SourceReply(_Reply):
    sync_workflow: _WorkflowReply | None = None
    id: str
    connection_id: str | None = None
    credential_configured: bool | None = None
    created_at: datetime
    knowledge_space_id: str
    last_synced_at: datetime | None = None
    metadata: dict[str, object]
    name: str
    permission_scope: list[str]
    status: KnowledgeFSSourceStatus
    sync_policy: _SyncPolicyReply | None = None
    type: KnowledgeFSSourceType
    updated_at: datetime
    uri: str
    version: int = Field(ge=1)


class _SourcePageReply(_Reply):
    data: list[_SourceReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _ProviderFieldReply(_Reply):
    description: str | None = None
    format: KnowledgeFSSourceFieldFormat | None = None
    name: str
    required: bool
    secret: bool
    type: KnowledgeFSSourceFieldType


class _ProviderReply(_Reply):
    auth_kinds: list[KnowledgeFSSourceAuthKind]
    available: bool
    capabilities: list[KnowledgeFSSourceCapability]
    configuration: list[_ProviderFieldReply]
    display_name: str
    id: str
    unavailable_reason: str | None = None


class _ProvidersReply(_Reply):
    data: list[_ProviderReply] = Field(validation_alias=_items_or_data())


class _ConnectionReply(_Reply):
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


class _ConnectionPageReply(_Reply):
    data: list[_ConnectionReply] = Field(validation_alias=_items_or_data())
    next_cursor: str | None = None


class _CredentialTestReply(_Reply):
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


_SOURCE = TypeAdapter(Source)
_SOURCE_PAGE = TypeAdapter(SourcePage)
_SYNC_POLICY = TypeAdapter(SourceSyncPolicy)
_WORKFLOW = TypeAdapter(SourceWorkflow)
_PROVIDERS = TypeAdapter(SourceProviders)
_CONNECTION = TypeAdapter(SourceConnection)
_CONNECTION_PAGE = TypeAdapter(SourceConnectionPage)
_CREDENTIAL_TEST = TypeAdapter(CredentialTest)
_JSON_OBJECT = TypeAdapter(dict[str, object])


def _read[RecordT](reply: type[_Reply], record: TypeAdapter[RecordT], body: JsonValue) -> RecordT:
    try:
        return record.validate_python(reply.model_validate(body).model_dump(by_alias=False))
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid sources reply") from error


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
        return _read(_SourceReply, _SOURCE, self._remote.json(grant=grant, payload=body))

    def get_source(self, *, grant: SpaceGrant, source_id: str) -> Source:
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id))
        return _read(_SourceReply, _SOURCE, reply)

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
        return _read(_SourceReply, _SOURCE, reply)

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
        return _read(_WorkflowReply, _WORKFLOW, reply)

    def get_sync_policy(self, *, grant: SpaceGrant, source_id: str) -> SourceSyncPolicy:
        reply = self._remote.json(grant=grant, path_parameters=_source_path(source_id))
        return _read(_SyncPolicyReply, _SYNC_POLICY, reply)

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
        return _read(_SyncPolicyReply, _SYNC_POLICY, reply)


def read_source_workflow(reply: JsonValue) -> SourceWorkflow:
    """A source import or sync run, read from a KnowledgeFS reply.

    Raises ``KnowledgeFSRemoteReplyInvalidError`` when the reply is not a run.
    """
    return _read(_WorkflowReply, _WORKFLOW, reply)


class FacadeSourceReimports:
    """Starts a source's new import through the Add source import commit, which still runs on the data facade.

    The commit sends the import and hands the run to ``finalize_source_import``. The facade reports
    refusals in its own terms; they are raised here as the errors every Sources use case raises.
    """

    def __init__(self, *, load_facade: Callable[[], KnowledgeFSDataFacade]) -> None:
        # Loaded per call: an unconfigured deployment must fail the request, not the process start.
        self._load_facade = load_facade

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
        try:
            workflow = commit_source_import(
                facade=self._load_facade(),
                tenant_id=workspace_id,
                account_id=account_id,
                control_space_id=control_space_id,
                source_id=source_id,
                payload=_import_payload(content),
                idempotency_key=idempotency_key,
                source_update=KnowledgeFSSourceImportConfigurationPayload.model_validate(
                    _present(
                        ("expectedVersion", source_update.expected_version),
                        ("metadata", _json_object(source_update.metadata)),
                        ("name", source_update.name),
                        ("providerParameters", _json_object(source_update.provider_parameters)),
                        ("status", None if source_update.status is None else source_update.status.value),
                        ("uri", source_update.uri),
                    )
                ),
            )
        except KnowledgeFSProductNotFoundError as error:
            raise KnowledgeFSSpaceNotFoundError("KnowledgeFS control-space was not found") from error
        except PermissionError as error:
            raise KnowledgeFSAccessDeniedError("KnowledgeFS operation is not allowed") from error
        except ValidationError as error:
            raise SourceReimportInvalidError("KnowledgeFS source import was invalid") from error
        return read_source_workflow(workflow.model_dump(mode="json"))


def _import_payload(content: ContentReselection) -> KnowledgeFSAsyncSourceImport:
    sync_policy = KnowledgeFSDeferredSyncPolicyPayload.model_validate(_sync_policy_body(content.sync_policy))
    selection = content.selection
    match selection:
        case WebsiteSelection():
            return KnowledgeFSAsyncWebsiteCrawlImportPayload.model_validate(
                {"kind": "website-crawl-import", "sourceUrls": list(selection.source_urls), "syncPolicy": sync_policy}
            )
        case OnlineDocumentSelection():
            return KnowledgeFSAsyncOnlineDocumentImportPayload.model_validate(
                {
                    "kind": "online-document-import",
                    "items": [
                        KnowledgeFSOnlineDocumentWorkflowImportItemPayload.model_validate(
                            _present(
                                ("etag", item.etag),
                                ("lastEditedTime", item.last_edited_time),
                                ("name", item.name),
                                ("pageId", item.page_id),
                                ("providerItemId", item.provider_item_id),
                                ("type", item.type),
                                ("workspaceId", item.workspace_id),
                            )
                        )
                        for item in selection.items
                    ],
                    "syncPolicy": sync_policy,
                }
            )
        case OnlineDriveSelection():
            return KnowledgeFSAsyncOnlineDriveImportPayload.model_validate(
                {
                    "kind": "online-drive-import",
                    "items": [
                        KnowledgeFSOnlineDriveWorkflowImportItemPayload.model_validate(
                            _present(
                                ("bucket", item.bucket),
                                ("etag", item.etag),
                                ("id", item.id),
                                ("mimeType", item.mime_type),
                                ("name", item.name),
                                ("providerItemId", item.provider_item_id),
                            )
                        )
                        for item in selection.items
                    ],
                    "syncPolicy": sync_policy,
                }
            )
