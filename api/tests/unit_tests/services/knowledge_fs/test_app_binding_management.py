from __future__ import annotations

from collections.abc import Callable
from typing import Literal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from typing_extensions import TypedDict

from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAppSpaceJoinStatus,
    KnowledgeFSAppSpaceJoinType,
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSCapabilityIssuanceAudit,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
    KnowledgeFSExternalAccessPolicy,
    KnowledgeFSLifecycleOutbox,
)
from repositories.knowledge_fs.app_bindings import SQLAlchemyAppBindings, SQLKnowledgeFSAppCatalog
from repositories.knowledge_fs.authorization import SQLAlchemyKnowledgeFSAuthorization
from repositories.knowledge_fs.product_spaces import SQLAlchemyProductSpaces
from repositories.knowledge_fs.publication import stage_published_agent_knowledge_bindings
from repositories.knowledge_fs.revocation_commands import KnowledgeFSRevocationCommandProducer
from services.knowledge_fs.app_binding_management import (
    KnowledgeFSAppBindingAuthorizationPort,
    KnowledgeFSAppBindingManagementError,
    KnowledgeFSAppBindingManagementService,
)
from services.knowledge_fs.batch_capability import KnowledgeFSBatchCapabilityBroker
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_authorization import (
    DifyKnowledgeFSProductRBACPort,
    KnowledgeFSProductNotFoundError,
)
from services.knowledge_fs.product_dto import KnowledgeFSAppBindingPayload, KnowledgeFSAppBindingResponse
from services.knowledge_fs.product_remote import UnavailableKnowledgeFSProductRemote
from services.knowledge_fs.product_service import KnowledgeFSProductService


class _BindingSyncArgs(TypedDict, closed=True):
    tenant_id: str
    actor_account_id: str
    app_id: str
    control_space_ids: list[str]


class ProductAuthorization:
    def __init__(
        self,
        *,
        fail_on: str | None = None,
        permissions: frozenset[KnowledgeFSProductPermission] = frozenset(KnowledgeFSProductPermission),
    ) -> None:
        self.calls: list[dict[str, object]] = []
        self.fail_on = fail_on
        self.permissions = permissions

    def authorize_control_space(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        if kwargs["control_space_id"] == self.fail_on or kwargs["permission"] not in self.permissions:
            raise PermissionError("forbidden")
        return object()


class AppCatalog:
    def __init__(self, *, supported: bool = True) -> None:
        self.supported = supported

    def lock_for_binding(self, **kwargs: object) -> bool:
        _ = kwargs
        return self.supported


class Revocations:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def enqueue_principal_grants(self, **kwargs: object) -> None:
        self.calls.append(kwargs)


def _service(
    sqlite_session: Session,
    *,
    product: KnowledgeFSAppBindingAuthorizationPort | None = None,
    apps: AppCatalog | None = None,
    revocations: Revocations | KnowledgeFSRevocationCommandProducer | None = None,
) -> KnowledgeFSAppBindingManagementService:
    return KnowledgeFSAppBindingManagementService(
        _store(sqlite_session, apps, revocations), product=product or ProductAuthorization()
    )


def _store(
    sqlite_session: Session,
    apps: AppCatalog | SQLKnowledgeFSAppCatalog | None = None,
    revocations: Revocations | KnowledgeFSRevocationCommandProducer | None = None,
) -> SQLAlchemyAppBindings:
    return SQLAlchemyAppBindings(
        sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False),
        apps=apps or AppCatalog(),
        revocations=revocations or KnowledgeFSRevocationCommandProducer(),  # type: ignore[arg-type]
    )


def _publish_workflow(
    service: KnowledgeFSAppBindingManagementService,
    session: Session,
    *,
    tenant_id: str,
    actor_account_id: str,
    app_id: str,
    control_space_ids: list[str],
    revocations: Revocations | None = None,
) -> list[KnowledgeFSAppBindingResponse]:
    targets = service.authorize_bindings(
        tenant_id=tenant_id, actor_account_id=actor_account_id, control_space_ids=control_space_ids
    )
    return _store(session, revocations=revocations).stage_authorized_bindings(
        session=session,
        tenant_id=tenant_id,
        actor_account_id=actor_account_id,
        app_id=app_id,
        control_space_ids=targets,
        caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
    )


def _publish_agent(service: KnowledgeFSAppBindingManagementService, session: Session, args: _BindingSyncArgs) -> None:
    targets = service.authorize_bindings(
        tenant_id=args["tenant_id"],
        actor_account_id=args["actor_account_id"],
        control_space_ids=args["control_space_ids"],
    )
    stage_published_agent_knowledge_bindings(
        session,
        tenant_id=args["tenant_id"],
        account_id=args["actor_account_id"],
        app_id=args["app_id"],
        control_space_ids=targets,
        load_stager=lambda: _store(session),
    )


@pytest.fixture
def binding_session(sqlite_session: Session) -> Session:
    space = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-1",
        state=KnowledgeFSControlSpaceState.ACTIVE,
        knowledge_space_id="space-1",
        knowledge_space_revision=3,
    )
    sqlite_session.add(space)
    sqlite_session.flush()
    sqlite_session.add_all(
        [
            KnowledgeFSExternalAccessPolicy(
                tenant_id="tenant-1",
                control_space_id=space.id,
                agent_enabled=True,
                workflow_enabled=True,
            ),
            KnowledgeFSAuthorizationRevision(
                tenant_id="tenant-1",
                control_space_id=space.id,
                external_access_epoch=4,
            ),
        ]
    )
    sqlite_session.commit()
    return sqlite_session


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
def test_binding_create_replay_and_reactivation_are_durable_and_epoch_guarded(binding_session: Session) -> None:
    service = _service(binding_session)
    space = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert space is not None
    payload = KnowledgeFSAppBindingPayload(app_id="app-1", caller_kind=KnowledgeFSAppSpaceJoinType.AGENT)

    created = service.upsert(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=payload,
    )
    replayed = service.upsert(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=payload,
    )
    service.revoke(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        app_id="app-1",
        caller_kind=KnowledgeFSAppSpaceJoinType.AGENT,
    )
    reactivated = service.upsert(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=payload,
    )

    revision = binding_session.scalar(select(KnowledgeFSAuthorizationRevision))
    rows = tuple(binding_session.scalars(select(AppKnowledgeFSSpaceJoin)))
    assert created.id == replayed.id == reactivated.id
    assert (created.revision, replayed.revision, reactivated.revision) == (0, 0, 2)
    assert reactivated.status is KnowledgeFSAppSpaceJoinStatus.ACTIVE
    assert len(rows) == 1
    assert revision is not None
    assert revision.external_access_epoch == 7


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
def test_binding_rejects_cross_tenant_or_wrong_app_kind_before_mutation(binding_session: Session) -> None:
    service = _service(binding_session, apps=AppCatalog(supported=False))
    space = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert space is not None

    with pytest.raises(KnowledgeFSAppBindingManagementError):
        service.upsert(
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            control_space_id=space.id,
            payload=KnowledgeFSAppBindingPayload(
                app_id="other-tenant-app",
                caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
            ),
        )

    assert binding_session.scalar(select(AppKnowledgeFSSpaceJoin)) is None
    revision = binding_session.scalar(select(KnowledgeFSAuthorizationRevision))
    assert revision is not None
    assert revision.external_access_epoch == 4


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
def test_binding_revoke_is_idempotent_and_enqueues_narrow_principal_revocation(binding_session: Session) -> None:
    from tests.helpers.unit.services.knowledge_fs_fakes import claims_summary, revoke_payload

    service = _service(binding_session, revocations=KnowledgeFSRevocationCommandProducer())
    space = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert space is not None
    service.upsert(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=KnowledgeFSAppBindingPayload(app_id="app-1", caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW),
    )

    binding_session.add(
        KnowledgeFSCapabilityIssuanceAudit(
            tenant_id=space.tenant_id,
            control_space_id=space.id,
            trace_id="trace-app",
            jti_hash="sha256:" + "c" * 64,
            claims_summary=claims_summary(
                tenant_id=space.tenant_id,
                control_space_id=space.id,
                caller_kind="workflow",
                grant_id="20000000-0000-4000-8000-000000000003",
                subject="dify-app:app-1",
            ),
        )
    )
    binding_session.commit()
    service.revoke(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        app_id="app-1",
        caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
    )
    service.revoke(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        app_id="app-1",
        caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
    )

    join = binding_session.scalar(select(AppKnowledgeFSSpaceJoin))
    assert join is not None
    assert join.status is KnowledgeFSAppSpaceJoinStatus.REVOKED
    assert join.revision == 1
    assert join.revoked_by_account_id == "owner-1"
    [command] = binding_session.scalars(select(KnowledgeFSLifecycleOutbox))
    assert revoke_payload(command)["principal"] == "dify-app:app-1"
    assert revoke_payload(command)["reason_code"] == "app_binding_revoked"
    revision = binding_session.scalars(select(KnowledgeFSAuthorizationRevision)).one()
    assert revision.external_access_epoch == 6
    assert revision.revoke_sequence == 1


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
def test_active_binding_count_is_distinct_by_app_and_requires_only_read_access(binding_session: Session) -> None:
    product = ProductAuthorization()
    service = _service(binding_session, product=product)
    space = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert space is not None
    for caller_kind in (KnowledgeFSAppSpaceJoinType.AGENT, KnowledgeFSAppSpaceJoinType.WORKFLOW):
        service.upsert(
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            control_space_id=space.id,
            payload=KnowledgeFSAppBindingPayload(app_id="app-1", caller_kind=caller_kind),
        )
    service.upsert(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        payload=KnowledgeFSAppBindingPayload(
            app_id="app-2",
            caller_kind=KnowledgeFSAppSpaceJoinType.AGENT,
        ),
    )
    service.revoke(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space.id,
        app_id="app-2",
        caller_kind=KnowledgeFSAppSpaceJoinType.AGENT,
    )

    assert (
        service.count_active(
            tenant_id="tenant-1",
            actor_account_id="viewer-1",
            control_space_id=space.id,
        )
        == 1
    )
    assert product.calls[-1]["permission"] is KnowledgeFSProductPermission.READ


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
def test_workflow_binding_sync_is_exact_atomic_and_revokes_removed_spaces(binding_session: Session) -> None:
    first = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert first is not None
    second = KnowledgeFSControlSpace(
        tenant_id="tenant-1",
        owner_account_id="owner-1",
        provisioning_key="provision-2",
        state=KnowledgeFSControlSpaceState.ACTIVE,
        knowledge_space_id="space-2",
        knowledge_space_revision=1,
    )
    binding_session.add(second)
    binding_session.flush()
    binding_session.add_all(
        [
            KnowledgeFSExternalAccessPolicy(
                tenant_id="tenant-1",
                control_space_id=second.id,
                agent_enabled=True,
                workflow_enabled=True,
            ),
            KnowledgeFSAuthorizationRevision(
                tenant_id="tenant-1",
                control_space_id=second.id,
                external_access_epoch=2,
            ),
        ]
    )
    binding_session.commit()
    revocations = Revocations()
    service = _service(binding_session, revocations=revocations)
    service.upsert(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=first.id,
        payload=KnowledgeFSAppBindingPayload(
            app_id="app-1",
            caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
        ),
    )

    synced = _publish_workflow(
        service,
        binding_session,
        revocations=revocations,
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        app_id="app-1",
        control_space_ids=[second.id, second.id],
    )

    rows = {row.control_space_id: row for row in binding_session.scalars(select(AppKnowledgeFSSpaceJoin)).all()}
    assert [binding.app_id for binding in synced] == ["app-1"]
    assert rows[first.id].status is KnowledgeFSAppSpaceJoinStatus.REVOKED
    assert rows[second.id].status is KnowledgeFSAppSpaceJoinStatus.ACTIVE
    assert len(revocations.calls) == 1
    assert revocations.calls[0]["control_space_id"] == first.id


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
def test_workflow_binding_sync_authorizes_every_target_before_mutation(binding_session: Session) -> None:
    space = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert space is not None
    service = _service(binding_session, product=ProductAuthorization(fail_on=space.id))

    with pytest.raises(PermissionError, match="forbidden"):
        _publish_workflow(
            service,
            binding_session,
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            app_id="app-1",
            control_space_ids=[space.id],
        )

    assert binding_session.scalar(select(AppKnowledgeFSSpaceJoin)) is None


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
def test_workflow_binding_sync_can_join_the_publish_transaction(binding_session: Session) -> None:
    space = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert space is not None
    service = _service(binding_session)

    _publish_workflow(
        service,
        binding_session,
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        app_id="app-1",
        control_space_ids=[space.id],
    )

    assert binding_session.scalar(select(AppKnowledgeFSSpaceJoin)) is not None
    binding_session.rollback()
    assert binding_session.scalar(select(AppKnowledgeFSSpaceJoin)) is None


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
def test_agent_sync_preserves_workflow_channel_and_rolls_back_with_publish(binding_session: Session) -> None:
    service = _service(binding_session)
    space = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert space is not None
    args: _BindingSyncArgs = {
        "tenant_id": "tenant-1",
        "actor_account_id": "owner-1",
        "app_id": "app-1",
        "control_space_ids": [space.id],
    }
    _publish_workflow(service, binding_session, **args)
    binding_session.commit()
    _publish_agent(service, binding_session, args)
    assert len(list(binding_session.scalars(select(AppKnowledgeFSSpaceJoin)))) == 2
    binding_session.rollback()
    assert [row.join_type for row in binding_session.scalars(select(AppKnowledgeFSSpaceJoin))] == [
        KnowledgeFSAppSpaceJoinType.WORKFLOW
    ]
    _publish_agent(service, binding_session, args)
    cleared: _BindingSyncArgs = {**args, "control_space_ids": []}
    _publish_agent(service, binding_session, cleared)
    rows = {row.join_type: row for row in binding_session.scalars(select(AppKnowledgeFSSpaceJoin))}
    assert rows[KnowledgeFSAppSpaceJoinType.WORKFLOW].status is KnowledgeFSAppSpaceJoinStatus.ACTIVE
    assert rows[KnowledgeFSAppSpaceJoinType.AGENT].status is KnowledgeFSAppSpaceJoinStatus.REVOKED


class ReadyWorkspace:
    def require_product_routes(self, *, tenant_id: str) -> None:
        assert tenant_id == "tenant-1"

    def require_capability_v2(self, *, tenant_id: str) -> None:
        raise AssertionError(f"Binding a space must not issue a capability for {tenant_id}")


@pytest.fixture
def shared_binding_service(
    binding_session: Session, config_overrides: Callable[..., None]
) -> KnowledgeFSAppBindingManagementService:
    config_overrides(RBAC_ENABLED=False)
    maker = sessionmaker(bind=binding_session.get_bind(), expire_on_commit=False)
    gate = ReadyWorkspace()
    product = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(maker),
        batch_capabilities=KnowledgeFSBatchCapabilityBroker(
            SQLAlchemyKnowledgeFSAuthorization(maker), cutover_gate=gate, issuer=None
        ),
        cutover_gate=gate,
        remote=UnavailableKnowledgeFSProductRemote(),
        rbac=DifyKnowledgeFSProductRBACPort(),
    )
    return _service(binding_session, product=product)


def _bind_for_app(
    session: Session,
    service: KnowledgeFSAppBindingManagementService,
    *,
    space_id: str,
    operation: Literal["draft", "workflow", "agent"],
) -> None:
    if operation == "draft":
        service.upsert_for_app(
            tenant_id="tenant-1",
            actor_account_id="member-1",
            control_space_id=space_id,
            payload=KnowledgeFSAppBindingPayload(app_id="app-1", caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW),
        )
    else:
        args: _BindingSyncArgs = {
            "tenant_id": "tenant-1",
            "actor_account_id": "member-1",
            "app_id": "app-1",
            "control_space_ids": [space_id],
        }
        if operation == "agent":
            _publish_agent(service, session, args)
        else:
            _publish_workflow(service, session, **args)


@pytest.mark.parametrize(
    "sqlite_session",
    [
        (
            KnowledgeFSControlSpace,
            KnowledgeFSControlSpacePermission,
            KnowledgeFSExternalAccessPolicy,
            KnowledgeFSAuthorizationRevision,
            KnowledgeFSCapabilityIssuanceAudit,
            KnowledgeFSLifecycleOutbox,
            AppKnowledgeFSSpaceJoin,
        )
    ],
    indirect=True,
)
class TestSharedSpaceBindings:
    @pytest.mark.parametrize("operation", ["draft", "workflow", "agent"])
    @pytest.mark.parametrize(
        "visibility",
        [KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS, KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS],
    )
    def test_shared_viewer_can_bind_for_debugging_and_publishing(
        self,
        binding_session: Session,
        shared_binding_service: KnowledgeFSAppBindingManagementService,
        operation: Literal["draft", "workflow", "agent"],
        visibility: KnowledgeFSControlSpaceVisibility,
    ) -> None:
        space = binding_session.scalar(select(KnowledgeFSControlSpace))
        assert space is not None
        space.visibility = visibility
        if visibility is KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS:
            binding_session.add(
                KnowledgeFSControlSpacePermission(
                    tenant_id="tenant-1",
                    control_space_id=space.id,
                    account_id="member-1",
                    role=KnowledgeFSControlSpacePermissionRole.VIEWER,
                )
            )
        binding_session.commit()

        _bind_for_app(binding_session, shared_binding_service, space_id=space.id, operation=operation)

        binding = binding_session.scalar(select(AppKnowledgeFSSpaceJoin))
        assert binding is not None
        assert binding.control_space_id == space.id
        assert binding.created_by_account_id == "member-1"
        assert binding.status is KnowledgeFSAppSpaceJoinStatus.ACTIVE
        assert binding.join_type is (
            KnowledgeFSAppSpaceJoinType.AGENT if operation == "agent" else KnowledgeFSAppSpaceJoinType.WORKFLOW
        )

    @pytest.mark.parametrize("operation", ["draft", "workflow", "agent"])
    @pytest.mark.parametrize("access", ["private", "unlisted", "other_tenant"])
    def test_unshared_or_cross_tenant_spaces_cannot_be_bound(
        self,
        binding_session: Session,
        shared_binding_service: KnowledgeFSAppBindingManagementService,
        operation: Literal["draft", "workflow", "agent"],
        access: str,
    ) -> None:
        space = binding_session.scalar(select(KnowledgeFSControlSpace))
        assert space is not None
        if access == "unlisted":
            space.visibility = KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS
        elif access == "other_tenant":
            space.tenant_id = "other-tenant"
            space.visibility = KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS
        binding_session.commit()

        with pytest.raises(KnowledgeFSProductNotFoundError):
            _bind_for_app(binding_session, shared_binding_service, space_id=space.id, operation=operation)

        assert binding_session.scalar(select(AppKnowledgeFSSpaceJoin)) is None

    @pytest.mark.parametrize("operation", ["draft", "workflow", "agent"])
    @pytest.mark.parametrize(
        "missing_permission", [KnowledgeFSProductPermission.READ, KnowledgeFSProductPermission.QUERY]
    )
    def test_binding_requires_both_read_and_query_even_with_access_configuration(
        self,
        binding_session: Session,
        operation: Literal["draft", "workflow", "agent"],
        missing_permission: KnowledgeFSProductPermission,
    ) -> None:
        space = binding_session.scalar(select(KnowledgeFSControlSpace))
        assert space is not None
        service = _service(
            binding_session,
            product=ProductAuthorization(permissions=frozenset(KnowledgeFSProductPermission) - {missing_permission}),
        )

        with pytest.raises(PermissionError, match="forbidden"):
            _bind_for_app(binding_session, service, space_id=space.id, operation=operation)

        assert binding_session.scalar(select(AppKnowledgeFSSpaceJoin)) is None

    @pytest.mark.parametrize("operation", ["list", "upsert", "revoke"])
    def test_shared_viewer_cannot_manage_space_grants(
        self,
        binding_session: Session,
        shared_binding_service: KnowledgeFSAppBindingManagementService,
        operation: str,
    ) -> None:
        space = binding_session.scalar(select(KnowledgeFSControlSpace))
        assert space is not None
        space.visibility = KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS
        binding_session.commit()

        if operation == "list":
            with pytest.raises(PermissionError):
                shared_binding_service.list(
                    tenant_id="tenant-1", actor_account_id="member-1", control_space_id=space.id
                )
        elif operation == "upsert":
            with pytest.raises(PermissionError):
                shared_binding_service.upsert(
                    tenant_id="tenant-1",
                    actor_account_id="member-1",
                    control_space_id=space.id,
                    payload=KnowledgeFSAppBindingPayload(
                        app_id="app-1", caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW
                    ),
                )
        else:
            with pytest.raises(PermissionError):
                shared_binding_service.revoke(
                    tenant_id="tenant-1",
                    actor_account_id="member-1",
                    control_space_id=space.id,
                    app_id="app-1",
                    caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
                )

        assert binding_session.scalar(select(AppKnowledgeFSSpaceJoin)) is None


def test_disjoint_publications_lock_the_same_app_before_reading_bindings(binding_session: Session) -> None:
    from sqlalchemy import event
    from sqlalchemy.engine import Connection

    from models.model import App, AppMode

    first = binding_session.scalar(select(KnowledgeFSControlSpace))
    assert first
    second = KnowledgeFSControlSpace(tenant_id="tenant-1", owner_account_id="owner-1", provisioning_key="new")
    binding_session.add_all(
        [
            App(
                id="app-1",
                tenant_id="tenant-1",
                name="workflow",
                mode=AppMode.WORKFLOW,
                enable_site=False,
                enable_api=False,
            ),
            second,
            KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=second.id),
        ]
    )
    binding_session.commit()
    store = _store(binding_session, SQLKnowledgeFSAppCatalog())
    statements: list[str] = []

    def record(_conn: Connection, statement: object, *_args: object) -> None:
        statements.append(str(statement))

    connection = binding_session.connection()
    event.listen(connection, "before_execute", record)
    try:
        for target in (first.id, second.id):
            statements.clear()
            store.stage_authorized_bindings(
                session=binding_session,
                tenant_id="tenant-1",
                actor_account_id="owner-1",
                app_id="app-1",
                control_space_ids=[target],
                caller_kind=KnowledgeFSAppSpaceJoinType.WORKFLOW,
            )
            assert "FROM apps" in statements[0]
            assert "FOR UPDATE" in statements[0]
            assert AppKnowledgeFSSpaceJoin.__tablename__ in statements[1]
    finally:
        event.remove(connection, "before_execute", record)
    assert list(
        binding_session.scalars(
            select(AppKnowledgeFSSpaceJoin.control_space_id).where(
                AppKnowledgeFSSpaceJoin.status == KnowledgeFSAppSpaceJoinStatus.ACTIVE
            )
        )
    ) == [second.id]
