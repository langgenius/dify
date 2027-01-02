"""Issue operation capabilities from already-authorized Dify product state."""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import NamedTuple, Protocol

import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.logging.context import get_request_id
from libs.datetime_utils import naive_utc_now
from models.enums import ApiTokenType
from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAppSpaceJoinStatus,
    KnowledgeFSAppSpaceJoinType,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
    KnowledgeFSExternalAccessPolicy,
    KnowledgeFSUpgradeDocument,
    KnowledgeFSUpgradeJob,
)
from models.model import ApiToken
from repositories.sqlalchemy_knowledge_fs_capability_issuance_reservation_repository import (
    SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository,
)
from services.knowledge_fs.admission_locks import (
    configure_postgres_wait_timeouts,
    is_postgres_timeout_error,
    lock_authorization_revision,
    lock_control_space,
)
from services.knowledge_fs.app_admission_service import KnowledgeFSAppPrincipalProfile
from services.knowledge_fs.cutover_runtime_gate import KnowledgeFSWorkspaceRuntimeGatePort
from services.knowledge_fs.operation_specs import KnowledgeFSProductOperation
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_operations import KNOWLEDGE_FS_PRODUCT_OPERATIONS, is_product_operation_ready
from services.knowledge_fs.product_remote import KnowledgeFSOperationUnavailableError
from services.knowledge_fs.product_service import KnowledgeFSProductService
from services.knowledge_fs.service_api_authorization import (
    KnowledgeFSServiceApiProfile,
    KnowledgeFSServiceApiScopeError,
)
from services.knowledge_fs_capability import (
    KNOWLEDGE_FS_CAPABILITY_OPERATIONS,
    CapabilityAuthzRevision,
    CapabilityCallerKind,
    CapabilityIssueRequest,
    CapabilityResource,
    IssuedKnowledgeFSCapability,
)

_logger = logging.getLogger(__name__)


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


class KnowledgeFSAuthorizationSnapshot(NamedTuple):
    authz_revision: CapabilityAuthzRevision
    content_policy_revision: int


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
        session_maker: sessionmaker[Session],
        *,
        cutover_gate: KnowledgeFSWorkspaceRuntimeGatePort,
        product: KnowledgeFSProductService,
        issuer: KnowledgeFSCapabilityIssuerPort | None,
    ) -> None:
        self._session_maker = session_maker
        self._cutover_gate = cutover_gate
        self._product = product
        self._issuer = issuer

    @contextmanager
    def _admission_transaction(self) -> Generator[Session]:
        """Open one bounded admission transaction and normalize wait timeouts."""
        try:
            with self._session_maker.begin() as session:
                configure_postgres_wait_timeouts(
                    session,
                    timeout_seconds=dify_config.KNOWLEDGE_FS_TIMEOUT_SECONDS,
                )
                yield session
        except DBAPIError as exc:
            if is_postgres_timeout_error(exc):
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS capability admission timed out") from exc
            raise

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
        reserved_at = time.monotonic()
        with self._admission_transaction() as session:
            revision = _lock_authorization_revision(
                session,
                tenant_id=tenant_id,
                control_space_id=control_space_id,
                operation=product_operation,
            )
            authorized = self._product.authorize_control_space_in_session(
                session=session,
                tenant_id=tenant_id,
                account_id=account_id,
                control_space_id=control_space_id,
                permission=product_operation.permission,
                require_active=True,
            )
            space = authorized.control_space
            knowledge_space_id = space.knowledge_space_id
            if knowledge_space_id is None:
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS control-space is not registered")
            request = _issue_request(
                capability_operation_id=capability_operation_id,
                tenant_id=tenant_id,
                control_space_id=control_space_id,
                knowledge_space_id=knowledge_space_id,
                principal_id=account_id,
                actor=f"dify-account:{account_id}",
                caller_kind="interactive",
                credential_revision=None,
                revision=revision,
                resource_id=resource_id,
                trace_id=normalized_trace_id,
            )
            SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository(session).reserve(request)
            knowledge_space_revision = space.knowledge_space_revision
        _emit_admission_phase(
            phase="reserved",
            outcome="ok",
            operation_id=operation_id,
            control_space_id=control_space_id,
            trace_id=normalized_trace_id,
            started_at=reserved_at,
        )
        issued = self._issue_reserved(
            issuer=issuer,
            request=request,
            operation_id=operation_id,
            knowledge_space_id=knowledge_space_id,
            knowledge_space_revision=knowledge_space_revision,
        )
        _emit_admission_phase(
            phase="issued",
            outcome="ok",
            operation_id=operation_id,
            control_space_id=control_space_id,
            trace_id=normalized_trace_id,
            started_at=reserved_at,
        )
        return issued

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
        reserved_at = time.monotonic()
        with self._admission_transaction() as session:
            revision = _lock_authorization_revision(
                session,
                tenant_id=profile.tenant_id,
                control_space_id=profile.control_space_id,
                operation=product_operation,
            )
            api_token, space, policy = _load_service_authorization(session, profile=profile)
            if (
                api_token.type is not ApiTokenType.DATASET
                or api_token.tenant_id != profile.tenant_id
                or policy is None
                or not policy.service_api_enabled
                or space.state is not KnowledgeFSControlSpaceState.ACTIVE
                or space.knowledge_space_id is None
            ):
                raise KnowledgeFSServiceApiScopeError("KnowledgeFS Service API access is no longer authorized")
            knowledge_space_id = space.knowledge_space_id
            request = _issue_request(
                capability_operation_id=capability_operation_id,
                tenant_id=profile.tenant_id,
                control_space_id=profile.control_space_id,
                knowledge_space_id=knowledge_space_id,
                principal_id=api_token.id,
                actor=f"dify-dataset-api-key:{api_token.id}",
                caller_kind="service",
                credential_revision=None,
                revision=revision,
                resource_id=resource_id,
                trace_id=normalized_trace_id,
            )
            SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository(session).reserve(request)
            knowledge_space_revision = space.knowledge_space_revision
        _emit_admission_phase(
            phase="reserved",
            outcome="ok",
            operation_id=operation_id,
            control_space_id=profile.control_space_id,
            trace_id=normalized_trace_id,
            started_at=reserved_at,
        )
        issued = self._issue_reserved(
            issuer=issuer,
            request=request,
            operation_id=operation_id,
            knowledge_space_id=knowledge_space_id,
            knowledge_space_revision=knowledge_space_revision,
        )
        _emit_admission_phase(
            phase="issued",
            outcome="ok",
            operation_id=operation_id,
            control_space_id=profile.control_space_id,
            trace_id=normalized_trace_id,
            started_at=reserved_at,
        )
        return issued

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
        reserved_at = time.monotonic()
        with self._admission_transaction() as session:
            revision = _lock_authorization_revision(
                session,
                tenant_id=profile.tenant_id,
                control_space_id=profile.control_space_id,
                operation=product_operation,
            )
            join, space, policy = _load_app_authorization(session, profile=profile)
            caller_kind = _app_caller_kind(profile.caller_kind)
            channel_enabled = (
                policy.agent_enabled
                if profile.caller_kind is KnowledgeFSAppSpaceJoinType.AGENT
                else policy.workflow_enabled
            )
            if (
                join.status is not KnowledgeFSAppSpaceJoinStatus.ACTIVE
                or capability_operation.action != profile.action
                or not channel_enabled
                or space.state is not KnowledgeFSControlSpaceState.ACTIVE
                or space.knowledge_space_id is None
            ):
                raise KnowledgeFSOperationUnavailableError("KnowledgeFS app binding is no longer authorized")
            knowledge_space_id = space.knowledge_space_id
            request = _issue_request(
                capability_operation_id=capability_operation_id,
                tenant_id=profile.tenant_id,
                control_space_id=profile.control_space_id,
                knowledge_space_id=knowledge_space_id,
                principal_id=profile.app_id,
                actor=f"dify-app:{profile.app_id}",
                caller_kind=caller_kind,
                credential_revision=None,
                revision=revision,
                resource_id=resource_id,
                trace_id=normalized_trace_id,
            )
            SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository(session).reserve(request)
            knowledge_space_revision = space.knowledge_space_revision
        _emit_admission_phase(
            phase="reserved",
            outcome="ok",
            operation_id=operation_id,
            control_space_id=profile.control_space_id,
            trace_id=normalized_trace_id,
            started_at=reserved_at,
        )
        issued = self._issue_reserved(
            issuer=issuer,
            request=request,
            operation_id=operation_id,
            knowledge_space_id=knowledge_space_id,
            knowledge_space_revision=knowledge_space_revision,
        )
        _emit_admission_phase(
            phase="issued",
            outcome="ok",
            operation_id=operation_id,
            control_space_id=profile.control_space_id,
            trace_id=normalized_trace_id,
            started_at=reserved_at,
        )
        return issued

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
        terminal_started_at = time.monotonic()
        try:
            issued = issuer.issue(request)
            _emit_admission_phase(
                phase="signed",
                outcome="ok",
                operation_id=request.operation_id,
                control_space_id=request.control_space_id,
                trace_id=request.trace_id,
                started_at=terminal_started_at,
            )
            with self._admission_transaction() as session:
                SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository(session).mark_issued(
                    tenant_id=request.namespace_id,
                    grant_id=request.grant_id,
                    issued_at=datetime.fromtimestamp(issued.claims.iat, tz=UTC).replace(tzinfo=None),
                    token_expires_at=datetime.fromtimestamp(issued.claims.exp, tz=UTC).replace(tzinfo=None),
                )
            _emit_admission_phase(
                phase="terminal_persisted",
                outcome="ok",
                operation_id=request.operation_id,
                control_space_id=request.control_space_id,
                trace_id=request.trace_id,
                started_at=terminal_started_at,
            )
        except Exception as issuance_error:
            try:
                with self._admission_transaction() as session:
                    SQLAlchemyKnowledgeFSCapabilityIssuanceReservationRepository(session).mark_failed(
                        tenant_id=request.namespace_id,
                        grant_id=request.grant_id,
                        failed_at=naive_utc_now(),
                        failure_code=type(issuance_error).__name__,
                    )
            except Exception as terminal_error:
                raise KnowledgeFSOperationUnavailableError(
                    "KnowledgeFS capability issuance terminal state could not be persisted"
                ) from terminal_error
            _emit_admission_phase(
                phase="terminal_failed",
                outcome="error",
                operation_id=request.operation_id,
                control_space_id=request.control_space_id,
                trace_id=request.trace_id,
                started_at=terminal_started_at,
            )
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


def _lock_authorization_revision(
    session: Session,
    *,
    tenant_id: str,
    control_space_id: str,
    operation: KnowledgeFSProductOperation,
) -> KnowledgeFSAuthorizationSnapshot:
    # Uploaded/imported documents publish enabled in KFS. No caller may query an upgrade
    # destination until every legacy-disabled document has a durable availability checkpoint,
    # even if the parent job failed or its post-success reconciliation has not run yet.
    if operation.permission is KnowledgeFSProductPermission.QUERY or operation.capability_operation_id in {
        "createQualityReplay",
        "matchGoldenQuestionEvidence",
    }:
        pending = session.scalar(
            sa.select(KnowledgeFSUpgradeDocument.id)
            .join(KnowledgeFSUpgradeJob, KnowledgeFSUpgradeJob.id == KnowledgeFSUpgradeDocument.job_id)
            .where(
                KnowledgeFSUpgradeJob.tenant_id == tenant_id,
                KnowledgeFSUpgradeJob.new_control_space_id == control_space_id,
                KnowledgeFSUpgradeDocument.tenant_id == tenant_id,
                KnowledgeFSUpgradeDocument.desired_enabled.is_(False),
                KnowledgeFSUpgradeDocument.availability_reconciled_at.is_(None),
            )
            .limit(1)
        )
        if pending is not None:
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS upgrade document availability is still pending")
    # Issuance is a read of authorization state: shared locks let concurrent
    # requests for the same Space proceed while still excluding writers that
    # change epochs, bindings, policy, or revoke reservations. The control
    # space is locked first to preserve the global writer lock order.
    lock_control_space(
        session,
        tenant_id=tenant_id,
        control_space_id=control_space_id,
        shared=True,
    )
    revision = lock_authorization_revision(
        session,
        tenant_id=tenant_id,
        control_space_id=control_space_id,
        shared=True,
    )
    if revision is None:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS authorization revision is missing")
    return KnowledgeFSAuthorizationSnapshot(
        authz_revision=CapabilityAuthzRevision(
            membership_epoch=revision.membership_epoch,
            space_acl_epoch=revision.space_acl_epoch,
            external_access_epoch=revision.external_access_epoch,
            credential_revision=None,
        ),
        content_policy_revision=revision.content_policy_revision,
    )


def _emit_admission_phase(
    *,
    phase: str,
    outcome: str,
    operation_id: str,
    control_space_id: str,
    trace_id: str,
    started_at: float,
) -> None:
    """Log sanitized admission phase timing without capability material."""
    _logger.info(
        "KnowledgeFS capability admission",
        extra={
            "knowledge_fs_admission": True,
            "phase": phase,
            "outcome": outcome,
            "operation_id": operation_id,
            "control_space_id": control_space_id,
            "trace_id": trace_id,
            "dify_request_id": get_request_id() or None,
            "elapsed_ms": round((time.monotonic() - started_at) * 1000, 2),
        },
    )


def _load_service_authorization(
    session: Session,
    *,
    profile: KnowledgeFSServiceApiProfile,
) -> tuple[ApiToken, KnowledgeFSControlSpace, KnowledgeFSExternalAccessPolicy | None]:
    row = session.execute(
        sa.select(
            ApiToken,
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
        )
        .join(
            KnowledgeFSControlSpace,
            KnowledgeFSControlSpace.tenant_id == ApiToken.tenant_id,
        )
        .outerjoin(
            KnowledgeFSExternalAccessPolicy,
            sa.and_(
                KnowledgeFSExternalAccessPolicy.tenant_id == KnowledgeFSControlSpace.tenant_id,
                KnowledgeFSExternalAccessPolicy.control_space_id == KnowledgeFSControlSpace.id,
            ),
        )
        .where(
            ApiToken.id == profile.api_token_id,
            ApiToken.tenant_id == profile.tenant_id,
            ApiToken.type == ApiTokenType.DATASET,
            KnowledgeFSControlSpace.id == profile.control_space_id,
        )
    ).one_or_none()
    if row is None:
        raise KnowledgeFSServiceApiScopeError("KnowledgeFS Service API access is no longer authorized")
    return row._t


def _load_app_authorization(
    session: Session,
    *,
    profile: KnowledgeFSAppPrincipalProfile,
) -> tuple[AppKnowledgeFSSpaceJoin, KnowledgeFSControlSpace, KnowledgeFSExternalAccessPolicy]:
    row = session.execute(
        sa.select(
            AppKnowledgeFSSpaceJoin,
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
        )
        .join(
            KnowledgeFSControlSpace,
            sa.and_(
                KnowledgeFSControlSpace.tenant_id == AppKnowledgeFSSpaceJoin.tenant_id,
                KnowledgeFSControlSpace.id == AppKnowledgeFSSpaceJoin.control_space_id,
            ),
        )
        .join(
            KnowledgeFSExternalAccessPolicy,
            sa.and_(
                KnowledgeFSExternalAccessPolicy.tenant_id == AppKnowledgeFSSpaceJoin.tenant_id,
                KnowledgeFSExternalAccessPolicy.control_space_id == AppKnowledgeFSSpaceJoin.control_space_id,
            ),
        )
        .where(
            AppKnowledgeFSSpaceJoin.tenant_id == profile.tenant_id,
            AppKnowledgeFSSpaceJoin.control_space_id == profile.control_space_id,
            AppKnowledgeFSSpaceJoin.app_id == profile.app_id,
            AppKnowledgeFSSpaceJoin.id == profile.join_id,
            AppKnowledgeFSSpaceJoin.join_type == profile.caller_kind,
        )
    ).one_or_none()
    if row is None:
        raise KnowledgeFSOperationUnavailableError("KnowledgeFS app binding is no longer authorized")
    return row._t


def _issue_request(
    *,
    capability_operation_id: str,
    tenant_id: str,
    control_space_id: str,
    knowledge_space_id: str,
    principal_id: str,
    actor: str,
    caller_kind: CapabilityCallerKind,
    credential_revision: int | None,
    revision: KnowledgeFSAuthorizationSnapshot,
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
        authz_revision=revision.authz_revision.model_copy(update={"credential_revision": credential_revision}),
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
