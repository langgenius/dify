"""Issue operation capabilities from already-authorized Dify product state."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import NamedTuple, Protocol

from enums.knowledge_fs import KnowledgeFSAppSpaceJoinType
from libs.datetime_utils import naive_utc_now
from services.knowledge_fs.authorization import (
    AppAccess,
    AuthorizationRevision,
    GrantTarget,
    KnowledgeFSAppPrincipalProfile,
    KnowledgeFSServiceApiProfile,
    ServiceAccess,
)
from services.knowledge_fs.cutover_runtime_gate import KnowledgeFSWorkspaceRuntimeGatePort
from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError, KnowledgeFSProductNotFoundError
from services.knowledge_fs.operation_specs import KnowledgeFSProductOperation
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_operations import KNOWLEDGE_FS_PRODUCT_OPERATIONS, is_product_operation_ready
from services.knowledge_fs.service_api_authorization import KnowledgeFSServiceApiScopeError
from services.knowledge_fs_capability import (
    KNOWLEDGE_FS_CAPABILITY_OPERATIONS,
    CapabilityAuthzRevision,
    CapabilityCallerKind,
    CapabilityIssueRequest,
    CapabilityResource,
    IssuedKnowledgeFSCapability,
)


class KnowledgeFSCapabilityIssuerPort(Protocol):
    def issue(self, request: CapabilityIssueRequest) -> IssuedKnowledgeFSCapability: ...


class KnowledgeFSIssuedProductCapability(NamedTuple):
    token: str
    expires_at: datetime
    operation_id: str
    knowledge_space_id: str
    knowledge_space_revision: int
    trace_id: str
    authorization_fingerprint: str | None = None


class ProductAuthorizer(Protocol):
    def authorize_control_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        permission: KnowledgeFSProductPermission,
        require_active: bool,
    ) -> object: ...


class CapabilityStore(Protocol):
    def interactive_target(self, tenant_id: str, control_space_id: str) -> GrantTarget: ...
    def reserve(
        self,
        *,
        tenant_id: str,
        control_space_id: str,
        principal: GrantTarget | KnowledgeFSAppPrincipalProfile | KnowledgeFSServiceApiProfile,
        require_available: bool,
        build: Callable[[GrantTarget, AppAccess | ServiceAccess | None], CapabilityIssueRequest],
    ) -> tuple[CapabilityIssueRequest, GrantTarget]:
        """Compare the pre-RBAC snapshot under Space and revision locks, then reserve atomically.
        The builder only validates detached facts and constructs the request. It performs no I/O.
        """
        ...

    def mark_issued(
        self, *, tenant_id: str, grant_id: str, issued_at: datetime, token_expires_at: datetime
    ) -> None: ...
    def mark_failed(self, *, tenant_id: str, grant_id: str, failed_at: datetime, failure_code: str) -> None: ...


class KnowledgeFSProductCapabilityIssuer(Protocol):
    def issue_interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability: ...

    def issue_namespace_interactive(
        self, *, tenant_id: str, account_id: str, operation_id: str, trace_id: str | None = None
    ) -> KnowledgeFSIssuedProductCapability: ...

    def issue_service(
        self,
        *,
        profile: KnowledgeFSServiceApiProfile,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability: ...


class KnowledgeFSAppCapabilityIssuer(Protocol):
    def issue_app(
        self,
        *,
        profile: KnowledgeFSAppPrincipalProfile,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability: ...


class KnowledgeFSCapabilityBroker:
    def __init__(
        self,
        store: CapabilityStore,
        *,
        cutover_gate: KnowledgeFSWorkspaceRuntimeGatePort,
        product: ProductAuthorizer,
        issuer: KnowledgeFSCapabilityIssuerPort | None,
    ) -> None:
        self._store = store
        self._cutover_gate = cutover_gate
        self._product = product
        self._issuer = issuer

    def issue_interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability:
        self._cutover_gate.require_capability_v2(tenant_id=tenant_id)
        product_operation, capability_operation_id = _operation_contract(operation_id)
        issuer = self._require_issuer()
        normalized_trace_id = _trace_id(trace_id)
        expected = self._store.interactive_target(tenant_id, control_space_id)
        self._product.authorize_control_space(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            permission=product_operation.permission,
            require_active=True,
        )
        return self._reserve_and_issue(
            issuer=issuer,
            operation=product_operation,
            operation_id=operation_id,
            capability_operation_id=capability_operation_id,
            tenant_id=tenant_id,
            control_space_id=control_space_id,
            principal=expected,
            principal_id=account_id,
            actor=f"dify-account:{account_id}",
            caller_kind="interactive",
            resource_id=resource_id,
            trace_id=normalized_trace_id,
        )

    def issue_namespace_interactive(
        self, *, tenant_id: str, account_id: str, operation_id: str, trace_id: str | None = None
    ) -> KnowledgeFSIssuedProductCapability:
        """Issue a namespace-only capability before a control Space exists.

        Console authentication and datasource credential ownership are established by the caller;
        the signed resource is restricted to this tenant and operation. Namespace previews never
        authorize a KnowledgeSpace child resource.
        """
        self._cutover_gate.require_capability_v2(tenant_id=tenant_id)
        _, capability_operation_id = _operation_contract(operation_id)
        issuer = self._require_issuer()
        normalized_trace_id = _trace_id(trace_id)
        operation = KNOWLEDGE_FS_CAPABILITY_OPERATIONS[capability_operation_id]
        if operation.resource_type != "namespace":
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS operation is not namespace-scoped")
        request = CapabilityIssueRequest(
            actor=f"dify-account:{account_id}",
            authz_revision=CapabilityAuthzRevision(
                membership_epoch=0, space_acl_epoch=0, external_access_epoch=0, credential_revision=None
            ),
            caller_kind="interactive",
            content_policy_revision=0,
            control_space_id=f"namespace:{tenant_id}",
            grant_id=str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"dify-kfs-namespace:{tenant_id}:{account_id}:{normalized_trace_id}")
            ),
            namespace_id=tenant_id,
            operation_id=capability_operation_id,
            principal_id=account_id,
            resource=CapabilityResource(type="namespace", id=tenant_id),
            trace_id=normalized_trace_id,
        )
        issued = issuer.issue(request)
        return KnowledgeFSIssuedProductCapability(
            token=issued.token,
            expires_at=datetime.fromtimestamp(issued.claims.exp, tz=UTC),
            operation_id=operation_id,
            knowledge_space_id=tenant_id,
            knowledge_space_revision=0,
            trace_id=normalized_trace_id,
        )

    def issue_service(
        self,
        *,
        profile: KnowledgeFSServiceApiProfile,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability:
        self._cutover_gate.require_capability_v2(tenant_id=profile.tenant_id)
        product_operation, capability_operation_id = _operation_contract(operation_id)
        issuer = self._require_issuer()
        normalized_trace_id = _trace_id(trace_id)
        return self._reserve_and_issue(
            issuer=issuer,
            operation=product_operation,
            operation_id=operation_id,
            capability_operation_id=capability_operation_id,
            tenant_id=profile.tenant_id,
            control_space_id=profile.control_space_id,
            principal=profile,
            principal_id=profile.api_token_id,
            actor=f"dify-dataset-api-key:{profile.api_token_id}",
            caller_kind="service",
            resource_id=resource_id,
            trace_id=normalized_trace_id,
        )

    def issue_app(
        self,
        *,
        profile: KnowledgeFSAppPrincipalProfile,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability:
        self._cutover_gate.require_capability_v2(tenant_id=profile.tenant_id)
        product_operation, capability_operation_id = _operation_contract(operation_id)
        issuer = self._require_issuer()
        normalized_trace_id = _trace_id(trace_id)
        capability_operation = KNOWLEDGE_FS_CAPABILITY_OPERATIONS[capability_operation_id]
        if capability_operation.action != profile.action:
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS app binding is no longer authorized")
        return self._reserve_and_issue(
            issuer=issuer,
            operation=product_operation,
            operation_id=operation_id,
            capability_operation_id=capability_operation_id,
            tenant_id=profile.tenant_id,
            control_space_id=profile.control_space_id,
            principal=profile,
            principal_id=profile.app_id,
            actor=f"dify-app:{profile.app_id}",
            caller_kind=_app_caller_kind(profile.caller_kind),
            resource_id=resource_id,
            trace_id=normalized_trace_id,
        )

    def _reserve_and_issue(
        self,
        *,
        issuer: KnowledgeFSCapabilityIssuerPort,
        operation: KnowledgeFSProductOperation,
        operation_id: str,
        capability_operation_id: str,
        tenant_id: str,
        control_space_id: str,
        principal: GrantTarget | KnowledgeFSAppPrincipalProfile | KnowledgeFSServiceApiProfile,
        principal_id: str,
        actor: str,
        caller_kind: CapabilityCallerKind,
        resource_id: str | None,
        trace_id: str,
    ) -> KnowledgeFSIssuedProductCapability:
        def build(target: GrantTarget, facts: AppAccess | ServiceAccess | None) -> CapabilityIssueRequest:
            if isinstance(principal, KnowledgeFSServiceApiProfile) and (
                not isinstance(facts, ServiceAccess)
                or not facts.scope.allows_knowledge_space(control_space_id)
                or not facts.space.channel_enabled
            ):
                raise KnowledgeFSServiceApiScopeError("KnowledgeFS Service API access is no longer authorized")
            if isinstance(principal, KnowledgeFSAppPrincipalProfile) and (
                not isinstance(facts, AppAccess)
                or facts.join_id != principal.join_id
                or not facts.space.channel_enabled
            ):
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS app binding is no longer authorized")
            return _issue_request(
                capability_operation_id=capability_operation_id,
                tenant_id=tenant_id,
                control_space_id=control_space_id,
                knowledge_space_id=target.knowledge_space_id,
                principal_id=principal_id,
                actor=actor,
                caller_kind=caller_kind,
                revision=target.revision,
                resource_id=resource_id,
                trace_id=trace_id,
            )

        try:
            request, target = self._store.reserve(
                tenant_id=tenant_id,
                control_space_id=control_space_id,
                principal=principal,
                require_available=operation.permission is KnowledgeFSProductPermission.QUERY
                or capability_operation_id in {"createQualityReplay", "matchGoldenQuestionEvidence"},
                build=build,
            )
        except KnowledgeFSProductNotFoundError as error:
            if isinstance(principal, KnowledgeFSServiceApiProfile):
                raise KnowledgeFSServiceApiScopeError(
                    "KnowledgeFS Service API access is no longer authorized"
                ) from error
            if isinstance(principal, KnowledgeFSAppPrincipalProfile):
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS app binding is no longer authorized") from error
            raise
        return self._issue_reserved(
            issuer=issuer,
            request=request,
            operation_id=operation_id,
            knowledge_space_id=target.knowledge_space_id,
            knowledge_space_revision=target.knowledge_space_revision,
        )

    def _require_issuer(self) -> KnowledgeFSCapabilityIssuerPort:
        if self._issuer is None:
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS Capability v2 is disabled")
        return self._issuer

    def _issue_reserved(
        self,
        *,
        issuer: KnowledgeFSCapabilityIssuerPort,
        request: CapabilityIssueRequest,
        operation_id: str,
        knowledge_space_id: str,
        knowledge_space_revision: int,
    ) -> KnowledgeFSIssuedProductCapability:
        try:
            issued = issuer.issue(request)
            self._store.mark_issued(
                tenant_id=request.namespace_id,
                grant_id=request.grant_id,
                issued_at=datetime.fromtimestamp(issued.claims.iat, tz=UTC).replace(tzinfo=None),
                token_expires_at=datetime.fromtimestamp(issued.claims.exp, tz=UTC).replace(tzinfo=None),
            )
        except Exception as issuance_error:
            try:
                self._store.mark_failed(
                    tenant_id=request.namespace_id,
                    grant_id=request.grant_id,
                    failed_at=naive_utc_now(),
                    failure_code=type(issuance_error).__name__,
                )
            except Exception as terminal_error:
                raise KnowledgeFSOperationUnavailableError(
                    "KnowledgeFS capability issuance terminal state could not be persisted"
                ) from terminal_error
            raise
        return KnowledgeFSIssuedProductCapability(
            token=issued.token,
            expires_at=datetime.fromtimestamp(issued.claims.exp, tz=UTC),
            operation_id=operation_id,
            knowledge_space_id=knowledge_space_id,
            knowledge_space_revision=knowledge_space_revision,
            trace_id=request.trace_id,
            authorization_fingerprint=hashlib.sha256(
                json.dumps(
                    {
                        "actor": request.actor,
                        "caller_kind": request.caller_kind,
                        "authz": request.authz_revision.model_dump(),
                        "content_policy_revision": request.content_policy_revision,
                        "content_scope_ids": sorted(request.content_scope_ids),
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest(),
        )


def _issue_request(
    *,
    capability_operation_id: str,
    tenant_id: str,
    control_space_id: str,
    knowledge_space_id: str,
    principal_id: str,
    actor: str,
    caller_kind: CapabilityCallerKind,
    revision: AuthorizationRevision,
    resource_id: str | None,
    trace_id: str,
) -> CapabilityIssueRequest:
    capability_operation = KNOWLEDGE_FS_CAPABILITY_OPERATIONS[capability_operation_id]
    if capability_operation.resource_type == "namespace":
        resource = CapabilityResource(type="namespace", id=tenant_id)
    elif capability_operation.resource_type == "knowledge_space":
        resource = CapabilityResource(type="knowledge_space", id=knowledge_space_id)
    elif capability_operation.resource_type in {
        "document",
        "job",
        "query",
        "research_task",
        "source",
        "upload_session",
    }:
        if resource_id is None:
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS child resource is required")
        resource = CapabilityResource(
            type=capability_operation.resource_type,
            id=resource_id,
            parent_id=knowledge_space_id,
        )
    else:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS product resource resolver is not registered")
    grant_id = str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"dify-kfs-capability:{tenant_id}:{caller_kind}:{principal_id}:{trace_id}",
        )
    )
    return CapabilityIssueRequest(
        actor=actor,
        authz_revision=CapabilityAuthzRevision(
            membership_epoch=revision.membership_epoch,
            space_acl_epoch=revision.space_acl_epoch,
            external_access_epoch=revision.external_access_epoch,
            credential_revision=None,
        ),
        caller_kind=caller_kind,
        content_policy_revision=revision.content_policy_revision,
        control_space_id=control_space_id,
        grant_id=grant_id,
        namespace_id=tenant_id,
        operation_id=capability_operation_id,
        principal_id=principal_id,
        resource=resource,
        trace_id=trace_id,
    )


def _trace_id(trace_id: str | None) -> str:
    normalized = (trace_id or str(uuid.uuid4())).strip()
    if not normalized:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS capability trace id is required")
    return normalized


def _operation_contract(operation_id: str) -> tuple[KnowledgeFSProductOperation, str]:
    product_operation = KNOWLEDGE_FS_PRODUCT_OPERATIONS.get(operation_id)
    if product_operation is None or not is_product_operation_ready(operation_id):
        raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {operation_id}")
    capability_operation_id = product_operation.capability_operation_id
    if capability_operation_id is None:
        raise KnowledgeFSOperationUnavailableError(f"KnowledgeFS operation is unavailable: {operation_id}")
    return product_operation, capability_operation_id


def _app_caller_kind(caller_kind: KnowledgeFSAppSpaceJoinType) -> CapabilityCallerKind:
    if caller_kind is KnowledgeFSAppSpaceJoinType.AGENT:
        return "agent"
    return "workflow"


__all__ = [
    "KnowledgeFSCapabilityBroker",
    "KnowledgeFSCapabilityIssuerPort",
    "KnowledgeFSIssuedProductCapability",
]
