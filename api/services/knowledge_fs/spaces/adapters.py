"""Adapters of the knowledge base use cases.

Dify's records of knowledge bases are read and changed through the control-plane services that
the capability broker, the members and app binding rules and the other transports share; these
adapters only translate between them and the use cases.
"""

from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from http import HTTPStatus
from typing import Protocol

from pydantic import JsonValue, TypeAdapter, ValidationError

from enums.knowledge_fs import KnowledgeFSControlSpaceVisibility
from models.knowledge_fs import (
    KnowledgeFSModelSelectionIntentPayload,
    KnowledgeFSRerankIntentPayload,
    KnowledgeFSRetrievalProfileIntentPayload,
    KnowledgeFSScoreThresholdIntentPayload,
)
from services.knowledge_fs.control_space_commands import (
    KnowledgeFSControlSpaceIntentConflictError,
    KnowledgeFSProvisionIntent,
    KnowledgeFSProvisionIntentResult,
)
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.product_dto import KnowledgeFSSpaceDetailResponse, KnowledgeFSSpaceListResponse
from services.knowledge_fs.product_service import AuthorizedKnowledgeFSControlSpace
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.space_tag_service import KnowledgeFSSpaceTagValidationError
from services.knowledge_fs.spaces.contracts import (
    InitialSource,
    ModelChoice,
    RetrievalProfileChoice,
    Space,
    SpaceCreated,
    SpaceFilter,
    SpaceMetadataChange,
    SpacePage,
    SpaceProvisioning,
    SpaceTag,
)
from services.knowledge_fs.spaces.errors import (
    SpaceIntentConflictError,
    SpaceMetadataRevisionConflictError,
    SpaceRequestInvalidError,
    SpaceTagsInvalidError,
)
from services.knowledge_fs.workspace_members import KnowledgeFSControlPlaneInvariantError

_SPACE = TypeAdapter(Space)
_SPACE_PAGE = TypeAdapter(SpacePage)


class _SpaceCatalog(Protocol):
    def require_product_routes(self, *, tenant_id: str) -> None: ...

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
    ) -> KnowledgeFSSpaceListResponse: ...

    def get_space(
        self, *, tenant_id: str, account_id: str, control_space_id: str
    ) -> KnowledgeFSSpaceDetailResponse: ...

    def authorize_control_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        permission: KnowledgeFSProductPermission,
    ) -> AuthorizedKnowledgeFSControlSpace: ...


class _WorkspacePermissions(Protocol):
    def workspace_permission_allowed(
        self, *, tenant_id: str, account_id: str, permission: KnowledgeFSProductPermission
    ) -> bool: ...


class ControlPlaneSpaceDirectory:
    def __init__(
        self, *, load_catalog: Callable[[], _SpaceCatalog], load_permissions: Callable[[], _WorkspacePermissions]
    ) -> None:
        # Loaded per call: an unconfigured deployment must fail the request, not the process start.
        self._load_catalog = load_catalog
        self._load_permissions = load_permissions

    def require_product_routes(self, *, workspace_id: str) -> None:
        with _space_errors():
            self._load_catalog().require_product_routes(tenant_id=workspace_id)

    def workspace_allows(self, *, workspace_id: str, account_id: str, permission: KnowledgeFSProductPermission) -> bool:
        with _space_errors():
            return self._load_permissions().workspace_permission_allowed(
                tenant_id=workspace_id, account_id=account_id, permission=permission
            )

    def list_spaces(self, *, workspace_id: str, account_id: str, space_filter: SpaceFilter) -> SpacePage:
        with _space_errors():
            page = self._load_catalog().list_spaces(
                tenant_id=workspace_id,
                account_id=account_id,
                page=space_filter.page,
                limit=space_filter.limit,
                creator_ids=None if space_filter.creator_ids is None else list(space_filter.creator_ids),
                tag_ids=None if space_filter.tag_ids is None else list(space_filter.tag_ids),
                query=space_filter.query,
            )
            return _SPACE_PAGE.validate_python(page.model_dump(by_alias=False))

    def get_space(self, *, workspace_id: str, account_id: str, control_space_id: str) -> Space:
        with _space_errors():
            space = self._load_catalog().get_space(
                tenant_id=workspace_id, account_id=account_id, control_space_id=control_space_id
            )
            return _SPACE.validate_python(space.model_dump(by_alias=False))

    def authorize(
        self, *, workspace_id: str, account_id: str, control_space_id: str, permission: KnowledgeFSProductPermission
    ) -> str | None:
        with _space_errors():
            authorized = self._load_catalog().authorize_control_space(
                tenant_id=workspace_id, account_id=account_id, control_space_id=control_space_id, permission=permission
            )
        return authorized.control_space.knowledge_space_id


class _ProvisioningCommands(Protocol):
    def create_provision_intent(self, intent: KnowledgeFSProvisionIntent) -> KnowledgeFSProvisionIntentResult: ...

    def request_deletion(
        self, *, tenant_id: str, control_space_id: str, operation_id: str, idempotency_key: str
    ) -> object: ...


class _ControlPlane(Protocol):
    def update_visibility(
        self,
        *,
        tenant_id: str,
        actor_account_id: str,
        control_space_id: str,
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None: ...

    def update_icon_background(
        self, *, tenant_id: str, actor_account_id: str, control_space_id: str, icon_background: str
    ) -> None: ...

    def advance_knowledge_space_revision(
        self, *, tenant_id: str, control_space_id: str, knowledge_space_id: str, revision: int
    ) -> None: ...


def _model_intent(model: ModelChoice) -> KnowledgeFSModelSelectionIntentPayload:
    return {"pluginId": model.plugin_id, "provider": model.provider, "model": model.model}


def _retrieval_profile_intent(profile: RetrievalProfileChoice) -> KnowledgeFSRetrievalProfileIntentPayload:
    rerank: KnowledgeFSRerankIntentPayload = {"enabled": profile.rerank_enabled}
    if profile.rerank_model is not None:
        rerank["model"] = _model_intent(profile.rerank_model)
    score_threshold: KnowledgeFSScoreThresholdIntentPayload = {
        "enabled": profile.score_threshold_enabled,
        "stage": profile.score_threshold_stage,
    }
    if profile.score_threshold_value is not None:
        score_threshold["value"] = profile.score_threshold_value
    return {
        "defaultMode": profile.default_mode,
        "reasoningModel": _model_intent(profile.reasoning_model),
        "rerank": rerank,
        "scoreThreshold": score_threshold,
        "topK": profile.top_k,
    }


class ControlPlaneSpaceRecords:
    def __init__(
        self, *, load_commands: Callable[[], _ProvisioningCommands], load_control_plane: Callable[[], _ControlPlane]
    ) -> None:
        self._load_commands = load_commands
        self._load_control_plane = load_control_plane

    def provision(self, provisioning: SpaceProvisioning) -> SpaceCreated:
        creation = provisioning.creation
        workspace_id = provisioning.workspace_id
        with _space_errors():
            result = self._load_commands().create_provision_intent(
                KnowledgeFSProvisionIntent(
                    tenant_id=workspace_id,
                    owner_account_id=provisioning.owner_account_id,
                    provisioning_key=f"dify:{workspace_id}:{creation.slug}",
                    operation_id=provisioning.operation_id,
                    idempotency_key=provisioning.idempotency_key,
                    name=creation.name,
                    slug=creation.slug,
                    icon=creation.icon,
                    description=creation.description,
                    model_intent=None if creation.embedding is None else _model_intent(creation.embedding),
                    profile_intent=None
                    if creation.retrieval is None
                    else _retrieval_profile_intent(creation.retrieval),
                    visibility=creation.visibility,
                    member_account_ids=creation.member_account_ids,
                )
            )
        return SpaceCreated(
            control_space_id=result.control_space.id,
            state=result.control_space.state,
            operation_id=provisioning.operation_id,
            model_setup_required=result.model_setup_required,
        )

    def request_deletion(
        self, *, workspace_id: str, control_space_id: str, operation_id: str, idempotency_key: str
    ) -> None:
        with _space_errors():
            self._load_commands().request_deletion(
                tenant_id=workspace_id,
                control_space_id=control_space_id,
                operation_id=operation_id,
                idempotency_key=idempotency_key,
            )

    def update_visibility(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None:
        with _space_errors():
            self._load_control_plane().update_visibility(
                tenant_id=workspace_id,
                actor_account_id=account_id,
                control_space_id=control_space_id,
                visibility=visibility,
            )

    def update_icon_background(
        self, *, workspace_id: str, account_id: str, control_space_id: str, icon_background: str
    ) -> None:
        with _space_errors():
            self._load_control_plane().update_icon_background(
                tenant_id=workspace_id,
                actor_account_id=account_id,
                control_space_id=control_space_id,
                icon_background=icon_background,
            )

    def advance_revision(
        self, *, workspace_id: str, control_space_id: str, knowledge_space_id: str, revision: int
    ) -> None:
        with _space_errors():
            self._load_control_plane().advance_knowledge_space_revision(
                tenant_id=workspace_id,
                control_space_id=control_space_id,
                knowledge_space_id=knowledge_space_id,
                revision=revision,
            )


def _metadata_body(grant: SpaceGrant, change: SpaceMetadataChange) -> JsonValue:
    if grant.knowledge_space_revision <= 0:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS metadata revision is not available")
    body: dict[str, JsonValue] = {"expectedRevision": grant.knowledge_space_revision}
    if change.name is not None:
        body["name"] = change.name
    if change.icon is not None:
        body["iconRef"] = change.icon
    if change.description is not None:
        body["description"] = change.description
    return body


def _updated_revision(reply: JsonValue, *, knowledge_space_id: str) -> int:
    # An unexpected reply is reported as unavailable, as the console always has.
    if not isinstance(reply, dict):
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS returned an invalid Space update response")
    revision = reply.get("revision")
    if (
        reply.get("id") != knowledge_space_id
        or not isinstance(revision, int)
        or isinstance(revision, bool)
        or revision < 1
    ):
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS returned an invalid Space update response")
    return revision


class RemoteSpaceMetadataGateway:
    def __init__(self, *, remote: KnowledgeFSRemoteCalls) -> None:
        self._remote = remote

    def update(self, *, grant: SpaceGrant, change: SpaceMetadataChange) -> int:
        try:
            reply = self._remote.json(grant=grant, payload=_metadata_body(grant, change))
        except KnowledgeFSProductRequestRejectedError as error:
            if error.status_code != HTTPStatus.CONFLICT:
                raise
            raise SpaceMetadataRevisionConflictError(
                "KnowledgeFS metadata revision moved on", failure=error.failure
            ) from error
        return _updated_revision(reply, knowledge_space_id=grant.knowledge_space_id)


class _TagResponse(Protocol):
    id: str
    name: str


class _TagStore(Protocol):
    def list_tags(self, *, tenant_id: str, account_id: str, control_space_id: str) -> Sequence[_TagResponse]: ...

    def replace_tags(
        self, *, tenant_id: str, account_id: str, control_space_id: str, tag_ids: list[str]
    ) -> Sequence[_TagResponse]: ...


class ControlPlaneSpaceTags:
    def __init__(self, *, load_tags: Callable[[], _TagStore]) -> None:
        self._load_tags = load_tags

    def list_tags(self, *, workspace_id: str, account_id: str, control_space_id: str) -> tuple[SpaceTag, ...]:
        with _space_errors():
            tags = self._load_tags().list_tags(
                tenant_id=workspace_id, account_id=account_id, control_space_id=control_space_id
            )
        return tuple(SpaceTag(id=tag.id, name=tag.name) for tag in tags)

    def replace_tags(
        self, *, workspace_id: str, account_id: str, control_space_id: str, tag_ids: tuple[str, ...]
    ) -> tuple[SpaceTag, ...]:
        with _space_errors():
            try:
                tags = self._load_tags().replace_tags(
                    tenant_id=workspace_id,
                    account_id=account_id,
                    control_space_id=control_space_id,
                    tag_ids=list(tag_ids),
                )
            except KnowledgeFSSpaceTagValidationError as error:
                raise SpaceTagsInvalidError(str(error)) from error
        return tuple(SpaceTag(id=tag.id, name=tag.name) for tag in tags)


class CeleryInitialSourceImports:
    def start(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        initial_source: InitialSource,
    ) -> None:
        from tasks.knowledge_fs_initial_source_tasks import import_initial_source

        import_initial_source.delay(
            tenant_id=workspace_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id=operation_id,
            payload=dict(initial_source),
        )


@contextmanager
def _space_errors() -> Generator[None]:
    """Translate what Dify's control-plane records refuse with into the errors the use cases name."""
    try:
        yield
    except KnowledgeFSProductNotFoundError as error:
        raise KnowledgeFSSpaceNotFoundError("KnowledgeFS control-space was not found") from error
    except PermissionError as error:
        raise KnowledgeFSAccessDeniedError("KnowledgeFS operation is not allowed") from error
    except KnowledgeFSControlSpaceIntentConflictError as error:
        raise SpaceIntentConflictError(str(error)) from error
    except (KnowledgeFSControlPlaneInvariantError, ValidationError) as error:
        # A record that fails validation was a 400 knowledge_fs_invalid_request on main.
        raise SpaceRequestInvalidError(str(error)) from error
