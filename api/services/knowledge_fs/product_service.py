"""KnowledgeFS product aggregation after Dify authorization and pagination."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Literal, Protocol

from enums.knowledge_fs import KnowledgeFSControlSpacePermissionRole, KnowledgeFSControlSpaceState
from services.knowledge_fs.authorization import AuthorizationRevision, AuthorizedKnowledgeFSControlSpace, ProductSpace
from services.knowledge_fs.batch_capability import (
    MAX_BATCH_SPACE_SUMMARIES,
    KnowledgeFSBatchCapabilityIssuerPort,
    KnowledgeFSBatchSpaceBinding,
)
from services.knowledge_fs.cutover_runtime_gate import KnowledgeFSWorkspaceRuntimeGatePort
from services.knowledge_fs.observability import (
    KnowledgeFSBatchStatusMetric,
    KnowledgeFSOperationalMetricsPort,
    get_knowledge_fs_operational_metrics,
)
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_authorization import (
    KnowledgeFSProductNotFoundError,
    KnowledgeFSProductRBACPort,
    effective_product_permissions,
    local_role_allows,
)
from services.knowledge_fs.product_dto import (
    KnowledgeFSSpaceDetailResponse,
    KnowledgeFSSpaceListItemResponse,
    KnowledgeFSSpaceListResponse,
    KnowledgeFSSpaceTagResponse,
    KnowledgeFSTechnicalSummary,
)
from services.knowledge_fs.product_remote import (
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRemoteError,
    KnowledgeFSProductRemotePort,
)

logger = logging.getLogger(__name__)

_MAX_SEARCH_CANDIDATES = 1_000
_MAX_PARALLEL_SUMMARY_BATCHES = 4


class ProductSpaces(Protocol):
    def candidates(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_ids: list[str] | None,
        creator_ids: list[str] | None,
        tag_ids: list[str] | None,
    ) -> tuple[tuple[ProductSpace, ...], dict[str, KnowledgeFSControlSpacePermissionRole | None]]: ...
    def local_access(
        self, tenant_id: str, account_id: str, control_space_id: str
    ) -> tuple[ProductSpace, KnowledgeFSControlSpacePermissionRole | None, AuthorizationRevision | None]: ...
    def page_details(
        self, tenant_id: str, control_space_ids: tuple[str, ...]
    ) -> tuple[dict[str, int], dict[str, list[KnowledgeFSSpaceTagResponse]]]: ...


class KnowledgeFSProductService:
    """Expose only Dify-authorized control-spaces and batch-fetch KFS summaries."""

    def __init__(
        self,
        store: ProductSpaces,
        *,
        batch_capabilities: KnowledgeFSBatchCapabilityIssuerPort,
        cutover_gate: KnowledgeFSWorkspaceRuntimeGatePort,
        remote: KnowledgeFSProductRemotePort,
        rbac: KnowledgeFSProductRBACPort,
        metrics: KnowledgeFSOperationalMetricsPort | None = None,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        self._store = store
        self._batch_capabilities = batch_capabilities
        self._cutover_gate = cutover_gate
        self._remote = remote
        self._rbac = rbac
        self._metrics = metrics or get_knowledge_fs_operational_metrics()
        self._clock = clock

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
        """List the Spaces the member can read; ``control_space_ids`` restricts the listing to those ids."""
        self.require_product_routes(tenant_id=tenant_id)
        candidates, local_roles = self._store.candidates(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_ids=control_space_ids,
            creator_ids=creator_ids,
            tag_ids=tag_ids,
        )
        rbac_permissions = self._rbac.permission_keys_by_control_space(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_ids=[space.id for space in candidates],
        )
        effective_permissions = {
            space.id: effective_product_permissions(
                local_roles.get(space.id),
                rbac_permissions.get(space.id, frozenset()),
            )
            for space in candidates
        }
        authorized_candidates = tuple(
            space for space in candidates if KnowledgeFSProductPermission.READ in effective_permissions[space.id]
        )

        normalized_query = query.strip().casefold() if query and query.strip() else None
        summary_candidates = authorized_candidates if normalized_query is not None else ()
        if len(summary_candidates) > _MAX_SEARCH_CANDIDATES:
            raise KnowledgeFSOperationUnavailableError(
                "KnowledgeFS space search exceeds the bounded authorized candidate limit"
            )
        summaries = self._fetch_summaries(
            tenant_id=tenant_id,
            account_id=account_id,
            bindings=tuple(
                KnowledgeFSBatchSpaceBinding(space.id, space.knowledge_space_id)
                for space in summary_candidates
                if space.state is KnowledgeFSControlSpaceState.ACTIVE and space.knowledge_space_id is not None
            ),
            trace_id=str(uuid.uuid4()),
            parallel=normalized_query is not None,
            strict=normalized_query is not None,
        )
        filtered_candidates = (
            tuple(
                space
                for space in authorized_candidates
                if _space_matches_query(space, summaries=summaries, query=normalized_query)
            )
            if normalized_query is not None
            else authorized_candidates
        )
        offset = (page - 1) * limit
        page_candidates = filtered_candidates[offset : offset + limit + 1]
        authorized = page_candidates[:limit]

        if normalized_query is None:
            summaries = self._fetch_summaries(
                tenant_id=tenant_id,
                account_id=account_id,
                bindings=tuple(
                    KnowledgeFSBatchSpaceBinding(space.id, space.knowledge_space_id)
                    for space in authorized
                    if space.state is KnowledgeFSControlSpaceState.ACTIVE and space.knowledge_space_id is not None
                ),
                trace_id=str(uuid.uuid4()),
            )

        linked_apps_by_control_space_id, tags_by_control_space_id = self._store.page_details(
            tenant_id, tuple(space.id for space in authorized)
        )

        return KnowledgeFSSpaceListResponse(
            data=[
                _list_item(
                    space,
                    summaries=summaries,
                    permission_keys=effective_permissions[space.id],
                    linked_apps=linked_apps_by_control_space_id.get(space.id, 0),
                    tags=tags_by_control_space_id.get(space.id, []),
                )
                for space in authorized
            ],
            page=page,
            limit=limit,
            has_more=len(page_candidates) > limit,
        )

    def authorize_control_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        permission: KnowledgeFSProductPermission,
        require_active: bool = False,
    ) -> AuthorizedKnowledgeFSControlSpace:
        self.require_product_routes(tenant_id=tenant_id)
        control_space, role, revision = self._store.local_access(tenant_id, account_id, control_space_id)
        rbac_permissions = self._rbac.permission_keys_by_control_space(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_ids=(control_space.id,),
        )
        permission_keys = effective_product_permissions(
            role,
            rbac_permissions.get(control_space.id, frozenset()),
        )
        _require_permission(role, permission_keys, permission)
        if require_active and (
            control_space.state is not KnowledgeFSControlSpaceState.ACTIVE or control_space.knowledge_space_id is None
        ):
            raise KnowledgeFSProductNotFoundError("KnowledgeFS space was not found")
        return AuthorizedKnowledgeFSControlSpace(control_space, permission, permission_keys, revision)

    def workflow_binding_grants(
        self, *, tenant_id: str, account_id: str, control_space_ids: list[str]
    ) -> dict[str, frozenset[KnowledgeFSProductPermission]]:
        """Read remote grants for the proposed publication without holding publication locks."""
        return self._rbac.permission_keys_by_control_space(
            tenant_id=tenant_id, account_id=account_id, control_space_ids=control_space_ids
        )

    @staticmethod
    def authorize_workflow_bindings(
        *,
        roles: dict[str, KnowledgeFSControlSpacePermissionRole | None],
        grants: dict[str, frozenset[KnowledgeFSProductPermission]],
    ) -> None:
        """Check the frozen targets against fresh local roles. Unseen targets have no grants."""
        for space_id, role in roles.items():
            permissions = effective_product_permissions(role, grants.get(space_id, frozenset()))
            _require_permission(role, permissions, KnowledgeFSProductPermission.READ)
            _require_permission(role, permissions, KnowledgeFSProductPermission.QUERY)

    def get_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
    ) -> KnowledgeFSSpaceDetailResponse:
        authorized = self.authorize_control_space(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            permission=KnowledgeFSProductPermission.READ,
        )
        space = authorized.control_space
        summaries = self._fetch_summaries(
            tenant_id=tenant_id,
            account_id=account_id,
            bindings=(KnowledgeFSBatchSpaceBinding(space.id, space.knowledge_space_id),)
            if space.knowledge_space_id
            else (),
            trace_id=str(uuid.uuid4()),
        )
        return _space_response(
            space,
            summaries=summaries,
            permission_keys=authorized.permission_keys,
        )

    def require_product_routes(self, *, tenant_id: str) -> None:
        self._cutover_gate.require_product_routes(tenant_id=tenant_id)

    def _fetch_summaries(
        self,
        *,
        tenant_id: str,
        account_id: str,
        bindings: tuple[KnowledgeFSBatchSpaceBinding, ...],
        trace_id: str,
        parallel: bool = False,
        strict: bool = False,
    ) -> dict[str, KnowledgeFSTechnicalSummary]:
        if len(bindings) <= MAX_BATCH_SPACE_SUMMARIES:
            return self._fetch_summary_batch(
                tenant_id=tenant_id,
                account_id=account_id,
                bindings=bindings,
                trace_id=trace_id,
                strict=strict,
            )
        batches = tuple(
            bindings[offset : offset + MAX_BATCH_SPACE_SUMMARIES]
            for offset in range(0, len(bindings), MAX_BATCH_SPACE_SUMMARIES)
        )
        summaries: dict[str, KnowledgeFSTechnicalSummary] = {}
        if parallel:
            with ThreadPoolExecutor(max_workers=min(_MAX_PARALLEL_SUMMARY_BATCHES, len(batches))) as executor:
                futures = tuple(
                    executor.submit(
                        self._fetch_summary_batch,
                        tenant_id=tenant_id,
                        account_id=account_id,
                        bindings=batch,
                        trace_id=str(uuid.uuid4()),
                        strict=strict,
                    )
                    for batch in batches
                )
                for future in futures:
                    summaries.update(future.result())
            return summaries
        for batch in batches:
            summaries.update(
                self._fetch_summary_batch(
                    tenant_id=tenant_id,
                    account_id=account_id,
                    bindings=batch,
                    trace_id=str(uuid.uuid4()),
                    strict=strict,
                )
            )
        return summaries

    def _fetch_summary_batch(
        self,
        *,
        tenant_id: str,
        account_id: str,
        bindings: tuple[KnowledgeFSBatchSpaceBinding, ...],
        trace_id: str,
        strict: bool,
    ) -> dict[str, KnowledgeFSTechnicalSummary]:
        if not bindings:
            return {}
        started_at = self._clock()
        requested_spaces = len(bindings)
        try:
            capability = self._batch_capabilities.issue_interactive(
                tenant_id=tenant_id,
                account_id=account_id,
                bindings=bindings,
                trace_id=trace_id,
            )
            knowledge_space_ids = tuple(binding.knowledge_space_id for binding in bindings)
            summaries = self._remote.batch_space_summaries(
                namespace_id=tenant_id,
                knowledge_space_ids=knowledge_space_ids,
                capability_token=capability.token,
                trace_id=trace_id,
            )
        except Exception as exc:
            self._record_batch_metric(
                started_at=started_at,
                missing_spaces=requested_spaces,
                outcome="failed",
                requested_spaces=requested_spaces,
                returned_spaces=0,
            )
            if strict:
                if isinstance(exc, (KnowledgeFSOperationUnavailableError, KnowledgeFSProductRemoteError)):
                    raise
                raise KnowledgeFSProductRemoteError("KnowledgeFS search summaries are unavailable") from exc
            return {}
        requested_ids = frozenset(knowledge_space_ids)
        filtered = {space_id: summary for space_id, summary in summaries.items() if space_id in requested_ids}
        missing_spaces = requested_spaces - len(filtered)
        self._record_batch_metric(
            started_at=started_at,
            missing_spaces=missing_spaces,
            outcome="degraded" if missing_spaces else "success",
            requested_spaces=requested_spaces,
            returned_spaces=len(filtered),
        )
        if strict and missing_spaces:
            raise KnowledgeFSProductRemoteError("KnowledgeFS search summaries are incomplete")
        return filtered

    def _record_batch_metric(
        self,
        *,
        started_at: float,
        missing_spaces: int,
        outcome: Literal["degraded", "failed", "success"],
        requested_spaces: int,
        returned_spaces: int,
    ) -> None:
        try:
            duration_seconds = max(0.0, self._clock() - started_at)
            self._metrics.record_batch_status(
                KnowledgeFSBatchStatusMetric(
                    duration_seconds,
                    missing_spaces,
                    outcome,
                    requested_spaces,
                    returned_spaces,
                )
            )
        except Exception:
            logger.warning("KnowledgeFS batch status metric export failed", exc_info=True)


def _list_item(
    space: ProductSpace,
    *,
    summaries: dict[str, KnowledgeFSTechnicalSummary],
    permission_keys: tuple[KnowledgeFSProductPermission, ...],
    linked_apps: int,
    tags: list[KnowledgeFSSpaceTagResponse],
) -> KnowledgeFSSpaceListItemResponse:
    response = _space_response(space, summaries=summaries, permission_keys=permission_keys)
    return KnowledgeFSSpaceListItemResponse(**response.model_dump(), linked_apps=linked_apps, tags=tags)


def _space_matches_query(
    space: ProductSpace,
    *,
    summaries: dict[str, KnowledgeFSTechnicalSummary],
    query: str,
) -> bool:
    summary = summaries.get(space.knowledge_space_id or "")
    values = [space.provisioning_key]
    if summary is not None:
        values.extend((summary.name, summary.slug, summary.description or ""))
    return any(query in value.casefold() for value in values)


def _space_response(
    space: ProductSpace,
    *,
    summaries: dict[str, KnowledgeFSTechnicalSummary],
    permission_keys: tuple[KnowledgeFSProductPermission, ...],
) -> KnowledgeFSSpaceDetailResponse:
    summary = summaries.get(space.knowledge_space_id or "")
    if summary is not None:
        summary = summary.model_copy(update={"icon_background": space.icon_background})
    technical_status: Literal["available", "not_ready", "unavailable"]
    if space.state is not KnowledgeFSControlSpaceState.ACTIVE or space.knowledge_space_id is None:
        technical_status = "not_ready"
    elif summary is None:
        technical_status = "unavailable"
    else:
        technical_status = "available"
    return KnowledgeFSSpaceDetailResponse(
        control_space_id=space.id,
        created_at=space.created_at,
        state=space.state,
        visibility=space.visibility,
        owner_account_id=space.owner_account_id,
        knowledge_space_id=space.knowledge_space_id,
        resource_version=space.resource_version,
        permission_keys=list(permission_keys),
        technical_status=technical_status,
        technical_summary=summary,
        updated_at=space.updated_at,
    )


def _require_permission(
    role: KnowledgeFSControlSpacePermissionRole | None,
    permission_keys: tuple[KnowledgeFSProductPermission, ...],
    permission: KnowledgeFSProductPermission,
) -> None:
    """Conceal inaccessible spaces while distinguishing insufficient permissions on a readable space."""
    if not local_role_allows(role, permission) or permission not in permission_keys:
        if (
            permission is not KnowledgeFSProductPermission.READ
            and local_role_allows(role, KnowledgeFSProductPermission.READ)
            and KnowledgeFSProductPermission.READ in permission_keys
        ):
            raise PermissionError("KnowledgeFS operation is not allowed")
        raise KnowledgeFSProductNotFoundError("KnowledgeFS space was not found")


__all__ = ["AuthorizedKnowledgeFSControlSpace", "KnowledgeFSProductService"]
