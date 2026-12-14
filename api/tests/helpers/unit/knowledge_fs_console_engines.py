"""Recording stand-ins for Dify's own KnowledgeFS records behind the console routes.

Routes that read or change local control-plane records (Spaces, members, tags, app bindings,
datasource previews) end at these engines instead of the remote KnowledgeFS service. Each
stand-in has the engine's signature, writes every call to one ``EngineLog`` and answers from
the case's script, so the same case table can be replayed on any commit to record a baseline.
"""

from __future__ import annotations

import dataclasses
import enum
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import BaseModel, JsonValue

from models.account import Account
from models.knowledge_fs import KnowledgeFSControlSpace, KnowledgeFSLifecycleOperation, KnowledgeFSLifecycleOutbox
from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.control_space_commands import (
    KnowledgeFSDeletionIntentResult,
    KnowledgeFSProvisionIntent,
    KnowledgeFSProvisionIntentResult,
)
from services.knowledge_fs.product_dto import (
    KnowledgeFSAppBindingListResponse,
    KnowledgeFSAppBindingPayload,
    KnowledgeFSAppBindingResponse,
    KnowledgeFSExternalAccessPayload,
    KnowledgeFSExternalAccessResponse,
    KnowledgeFSInitialSourcePreviewPayload,
    KnowledgeFSInitialSourcePreviewResponse,
    KnowledgeFSInitialWebsiteSourcePreviewPayload,
    KnowledgeFSPermissionListResponse,
    KnowledgeFSSpaceDetailResponse,
    KnowledgeFSSpaceListResponse,
    KnowledgeFSSpaceTagResponse,
)
from services.knowledge_fs.product_remote import KnowledgeFSRemoteSSERequest, KnowledgeFSRemoteSSEResponse
from services.knowledge_fs.product_service import AuthorizedKnowledgeFSControlSpace
from services.knowledge_fs.query_images import KnowledgeFSQueryImageMetadata, KnowledgeFSQueryImagePreview
from services.knowledge_fs_capability import CapabilityPublicJwk, CapabilityPublicJwks
from tests.helpers.unit.knowledge_fs_console import RecordingCapabilityIssuer, RecordingRemote

SPACE_ID = "11111111-1111-1111-1111-111111111111"

# What an engine answers with: a value, or an error to raise.
type Answer = Callable[[], object]


def to_json(value: object) -> JsonValue:
    """The comparable form of an engine argument: models dumped, enums and rows reduced to values."""
    if isinstance(value, BaseModel):
        return {"__model__": type(value).__name__, **_mapping(value.model_dump(mode="json"))}
    if isinstance(value, enum.Enum):
        return to_json(value.value)
    if isinstance(value, Account):
        return {"account_id": value.id}
    if isinstance(value, KnowledgeFSControlSpace):
        return {"__row__": "KnowledgeFSControlSpace", "id": value.id}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        dumped: dict[str, JsonValue] = {}
        for item in dataclasses.fields(value):
            field_value = getattr(value, item.name)  # guard-ignore: no-new-getattr -- reads every dataclass field
            dumped[item.name] = to_json(field_value)
        return dumped
    if isinstance(value, Mapping):
        return _mapping(value)
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_json(item) for item in value]
    return type(value).__name__


def _mapping(value: Mapping[str, object] | Mapping[object, object]) -> dict[str, JsonValue]:
    return {str(key): to_json(item) for key, item in value.items()}


@dataclass
class EngineLog:
    """Every engine call of one request, in order, and the script the engines answer from."""

    calls: list[JsonValue] = field(default_factory=list)
    script: dict[str, Answer] = field(default_factory=dict)
    tasks: list[JsonValue] = field(default_factory=list)

    def reset(self, script: Mapping[str, Answer]) -> None:
        self.calls.clear()
        self.tasks.clear()
        self.script = {"bindings.count_active": lambda: 2, "rbac.workspace_permission_allowed": lambda: True}
        self.script.update(script)

    def call(self, name: str, **arguments: object) -> object:
        self.calls.append([name, {key: to_json(value) for key, value in arguments.items() if value is not None}])
        answer = self.script.get(name)
        if answer is None:
            return None
        result = answer()
        if isinstance(result, BaseException):
            raise result
        return result

    def answer[T](self, name: str, expected: type[T], **arguments: object) -> T:
        result = self.call(name, **arguments)
        if not isinstance(result, expected):
            raise TypeError(f"{name} answered with {type(result).__name__}, not {expected.__name__}")
        return result

    def record_task(self, name: str, **arguments: object) -> None:
        self.tasks.append([name, {key: to_json(value) for key, value in arguments.items()}])


class RecordingProductCatalog:
    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def require_product_routes(self, *, tenant_id: str) -> None:
        self._log.call("product.require_product_routes", tenant_id=tenant_id)

    def list_spaces(
        self,
        *,
        tenant_id: str,
        account_id: str,
        page: int,
        limit: int,
        creator_ids: list[str] | None = None,
        tag_ids: list[str] | None = None,
        query: str | None = None,
        control_space_ids: list[str] | None = None,
    ) -> KnowledgeFSSpaceListResponse:
        return self._log.answer(
            "product.list_spaces",
            KnowledgeFSSpaceListResponse,
            tenant_id=tenant_id,
            account_id=account_id,
            page=page,
            limit=limit,
            creator_ids=creator_ids,
            tag_ids=tag_ids,
            query=query,
            control_space_ids=control_space_ids,
        )

    def get_space(self, *, tenant_id: str, account_id: str, control_space_id: str) -> KnowledgeFSSpaceDetailResponse:
        return self._log.answer(
            "product.get_space",
            KnowledgeFSSpaceDetailResponse,
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
        )

    def authorize_control_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        permission: str,
        require_active: bool = False,
    ) -> AuthorizedKnowledgeFSControlSpace:
        return self._log.answer(
            "product.authorize_control_space",
            AuthorizedKnowledgeFSControlSpace,
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            permission=permission,
            require_active=require_active or None,
        )


class RecordingWorkspacePermissions:
    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def workspace_permission_allowed(self, *, tenant_id: str, account_id: str, permission: str) -> bool:
        return self._log.answer(
            "rbac.workspace_permission_allowed",
            bool,
            tenant_id=tenant_id,
            account_id=account_id,
            permission=permission,
        )


class RecordingSpaceCommands:
    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def create_provision_intent(self, intent: KnowledgeFSProvisionIntent) -> KnowledgeFSProvisionIntentResult:
        return self._log.answer("commands.create_provision_intent", KnowledgeFSProvisionIntentResult, intent=intent)

    def request_deletion(
        self, *, tenant_id: str, control_space_id: str, operation_id: str, idempotency_key: str
    ) -> KnowledgeFSDeletionIntentResult:
        return self._log.answer(
            "commands.request_deletion",
            KnowledgeFSDeletionIntentResult,
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            operation_id=operation_id,
            idempotency_key=idempotency_key,
        )


class RecordingControlPlane:
    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def list_permissions(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str
    ) -> KnowledgeFSPermissionListResponse:
        return self._log.answer(
            "control_plane.list_permissions",
            KnowledgeFSPermissionListResponse,
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
        )

    def replace_members(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, members: Sequence[object]
    ) -> KnowledgeFSPermissionListResponse:
        return self._log.answer(
            "control_plane.replace_members",
            KnowledgeFSPermissionListResponse,
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            members=list(members),
        )

    def get_external_access(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str
    ) -> KnowledgeFSExternalAccessResponse:
        return self._log.answer(
            "control_plane.get_external_access",
            KnowledgeFSExternalAccessResponse,
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
        )

    def update_external_access(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, payload: KnowledgeFSExternalAccessPayload
    ) -> KnowledgeFSExternalAccessResponse:
        return self._log.answer(
            "control_plane.update_external_access",
            KnowledgeFSExternalAccessResponse,
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            payload=payload,
        )

    def update_visibility(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, visibility: str
    ) -> None:
        self._log.call(
            "control_plane.update_visibility",
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            visibility=visibility,
        )

    def update_icon_background(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, icon_background: str
    ) -> None:
        self._log.call(
            "control_plane.update_icon_background",
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            icon_background=icon_background,
        )

    def advance_knowledge_space_revision(
        self, *, tenant_id: str, control_space_id: str, knowledge_space_id: str, revision: int
    ) -> None:
        self._log.call(
            "control_plane.advance_knowledge_space_revision",
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            knowledge_space_id=knowledge_space_id,
            revision=revision,
        )


class RecordingSpaceTags:
    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def list_tags(self, *, tenant_id: str, account_id: str, control_space_id: str) -> list[KnowledgeFSSpaceTagResponse]:
        return _tags(
            self._log.call(
                "tags.list_tags", tenant_id=tenant_id, account_id=account_id, control_space_id=control_space_id
            )
        )

    def replace_tags(
        self, *, tenant_id: str, account_id: str, control_space_id: str, tag_ids: list[str]
    ) -> list[KnowledgeFSSpaceTagResponse]:
        return _tags(
            self._log.call(
                "tags.replace_tags",
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                tag_ids=tag_ids,
            )
        )


def _tags(answer: object) -> list[KnowledgeFSSpaceTagResponse]:
    if not isinstance(answer, list):
        raise TypeError("tags answer with a list")
    return [tag for tag in answer if isinstance(tag, KnowledgeFSSpaceTagResponse)]


class RecordingAppBindings:
    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def list(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str
    ) -> KnowledgeFSAppBindingListResponse:
        return self._log.answer(
            "bindings.list",
            KnowledgeFSAppBindingListResponse,
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
        )

    def upsert(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, payload: KnowledgeFSAppBindingPayload
    ) -> KnowledgeFSAppBindingResponse:
        return self._log.answer(
            "bindings.upsert",
            KnowledgeFSAppBindingResponse,
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            payload=payload,
        )

    def revoke(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, app_id: str, caller_kind: str
    ) -> None:
        self._log.call(
            "bindings.revoke",
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
            app_id=app_id,
            caller_kind=caller_kind,
        )

    def count_active(self, *, tenant_id: str, actor_account_id: str, control_space_id: str) -> int:
        return self._log.answer(
            "bindings.count_active",
            int,
            tenant_id=tenant_id,
            actor_account_id=actor_account_id,
            control_space_id=control_space_id,
        )


type PreviewPayload = KnowledgeFSInitialSourcePreviewPayload | KnowledgeFSInitialWebsiteSourcePreviewPayload


class RecordingSourcePreviews:
    """The datasource preview engine; older commits pass the account row, newer ones its id."""

    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def require_visible_credential(
        self,
        *,
        tenant_id: str,
        payload: PreviewPayload,
        account_id: str | None = None,
        account: Account | None = None,
    ) -> None:
        self._log.call(
            "previews.require_visible_credential",
            tenant_id=tenant_id,
            account_id=account_id or (account.id if account else None),
            payload=payload,
        )

    def preview(
        self,
        *,
        tenant_id: str,
        payload: PreviewPayload,
        account_id: str | None = None,
        account: Account | None = None,
        is_canceled: Callable[[], bool] | None = None,
    ) -> KnowledgeFSInitialSourcePreviewResponse:
        return self._log.answer(
            "previews.preview",
            KnowledgeFSInitialSourcePreviewResponse,
            tenant_id=tenant_id,
            account_id=account_id or (account.id if account else None),
            payload=payload,
        )


class RecordingNamespaceIssuer(RecordingCapabilityIssuer):
    """Also grants the workspace-wide capability datasource previews run under."""

    def issue_namespace_interactive(
        self, *, tenant_id: str, account_id: str, operation_id: str, trace_id: str | None = None
    ) -> KnowledgeFSIssuedProductCapability:
        self.calls.append(
            {"tenant_id": tenant_id, "account_id": account_id, "namespace": "true", "operation_id": operation_id}
        )
        if self.error is not None and self.error_at in (None, len(self.calls) - 1):
            raise self.error
        return KnowledgeFSIssuedProductCapability(
            token="namespace-token",
            expires_at=datetime(2030, 1, 1, tzinfo=UTC),
            operation_id=operation_id,
            knowledge_space_id=tenant_id,
            knowledge_space_revision=0,
            trace_id=trace_id or "trace-1",
        )


@dataclass
class StreamScript:
    status: int = 200
    headers: tuple[tuple[str, str], ...] = (("x-upstream", "1"),)
    chunks: tuple[bytes, ...] = (b"event: a\ndata: 1\n\n", b"data: 2\n\n")


@dataclass
class StreamingRemote(RecordingRemote):
    """Also opens event streams; records each stream request and whether the stream was closed."""

    stream: StreamScript = field(default_factory=StreamScript)
    closed: list[bool] = field(default_factory=list)

    def execute_sse(self, request: KnowledgeFSRemoteSSERequest) -> KnowledgeFSRemoteSSEResponse:
        self.requests.append(
            {
                "sse": True,
                "operation_id": request.operation_id,
                "method": request.method,
                "path": request.path,
                "capability_token": request.capability_token,
                "trace_id": request.trace_id,
                "payload": request.payload,
                "query": [list(pair) for pair in request.query],
            }
        )
        if self.error is not None:
            raise self.error
        return KnowledgeFSRemoteSSEResponse(
            status_code=self.stream.status,
            headers=self.stream.headers,
            chunks=iter(self.stream.chunks),
            close=lambda: self.closed.append(True),
        )


def control_space(**changes: str | int | None) -> KnowledgeFSControlSpace:
    row = KnowledgeFSControlSpace(
        tenant_id="workspace-1", owner_account_id="account-1", provisioning_key="dify:w:space"
    )
    values: dict[str, str | int | None] = {
        "id": SPACE_ID,
        "state": "active",
        "knowledge_space_id": "ks-1",
        "knowledge_space_revision": 3,
        "visibility": "all_team_members",
    }
    values.update(changes)
    for key, value in values.items():
        setattr(row, key, value)
    return row


class RecordingQueryImages:
    """Stands in for the query-image file repository that reads uploaded files from the database.

    ``check_references`` answers from the ``images.validate`` script entry (nothing by default);
    ``load_previews`` returns a preview for the first file asked about.
    """

    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def check_references(
        self,
        *,
        tenant_id: str,
        account_id: str,
        upload_file_ids: Sequence[str],
        mark_used: bool,
    ) -> list[KnowledgeFSQueryImageMetadata]:
        self._log.call(
            "images.validate",
            tenant_id=tenant_id,
            account_id=account_id,
            upload_file_ids=list(upload_file_ids),
            mark_used=mark_used,
        )
        return []

    def load_previews(
        self, *, tenant_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> dict[str, KnowledgeFSQueryImagePreview]:
        self._log.call("images.previews", tenant_id=tenant_id, account_id=account_id, ids=list(upload_file_ids))
        return {
            file_id: KnowledgeFSQueryImagePreview(
                upload_file_id=file_id,
                name="a.png",
                mime_type="image/png",
                byte_size=10,
                preview_url=f"https://files.example/{file_id}",
            )
            for file_id in list(upload_file_ids)[:1]
        }


PUBLIC_JWK: CapabilityPublicJwk = {"kty": "RSA", "kid": "kid-1", "use": "sig", "alg": "RS256", "n": "abc", "e": "AQAB"}


class RecordingKeyIssuer:
    """The configured capability issuer, as far as publishing its public keys goes.

    ``create`` stands in for building the issuer from the deployment settings and answers from the
    ``keys.create`` script entry (the issuer itself by default); ``public_jwks`` answers from
    ``keys.public_jwks`` (one RSA key by default).
    """

    def __init__(self, log: EngineLog) -> None:
        self._log = log

    def create(self, **_settings: object) -> RecordingKeyIssuer | None:
        scripted = "keys.create" in self._log.script
        answer = self._log.call("keys.create")
        if not scripted:
            return self
        return answer if isinstance(answer, RecordingKeyIssuer) else None

    def public_jwks(self) -> CapabilityPublicJwks:
        answer = self._log.call("keys.public_jwks")
        if answer is None:
            return {"keys": [dict(PUBLIC_JWK)]}  # type: ignore[typeddict-item]
        return answer  # type: ignore[return-value]


def lifecycle_outbox(operation: KnowledgeFSLifecycleOperation) -> KnowledgeFSLifecycleOutbox:
    """The outbox row a lifecycle command leaves behind; the console never reads it."""
    return KnowledgeFSLifecycleOutbox(
        tenant_id="workspace-1",
        control_space_id=SPACE_ID,
        operation_id="operation-1",
        idempotency_key="intent-1",
        operation=operation,
        command_payload={
            "schema_version": 1,
            "idempotency_key": "intent-1",
            "expected_revision": 0,
            "knowledge_space_id": None,
            "provisioning_key": "dify:w:space",
        },
        expected_control_space_version=1,
    )
