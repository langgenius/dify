from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Never, override

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

import services.knowledge_fs.product_service as product_service_module
from models.account import TenantAccountJoin
from models.knowledge_fs import (
    AppKnowledgeFSSpaceJoin,
    KnowledgeFSAppSpaceJoinStatus,
    KnowledgeFSAppSpaceJoinType,
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpacePermission,
    KnowledgeFSControlSpacePermissionRole,
    KnowledgeFSControlSpaceState,
    KnowledgeFSControlSpaceVisibility,
)
from repositories.knowledge_fs.access import SQLAlchemyControlSpaceAccess, SQLKnowledgeFSWorkspaceMemberPort
from repositories.knowledge_fs.authorization import SQLAlchemyKnowledgeFSAuthorization
from repositories.knowledge_fs.product_spaces import SQLAlchemyProductSpaces
from repositories.knowledge_fs.revocation_commands import KnowledgeFSRevocationCommandProducer
from repositories.sqlalchemy_knowledge_fs_control_space_repository import (
    resolve_local_roles,
    visible_control_space_statement,
)
from services.knowledge_fs.batch_capability import (
    KnowledgeFSBatchSpaceBinding,
    KnowledgeFSIssuedBatchCapability,
)
from services.knowledge_fs.capability_broker import KnowledgeFSCapabilityBroker
from services.knowledge_fs.control_plane_service import KnowledgeFSControlPlaneService
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.product_dto import KnowledgeFSTechnicalSummary
from services.knowledge_fs.product_remote import (
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRemoteError,
    KnowledgeFSRemoteJSONRequest,
    UnavailableKnowledgeFSProductRemote,
)
from services.knowledge_fs.product_service import KnowledgeFSProductService
from services.knowledge_fs_capability import CapabilityIssueRequest
from tests.helpers.unit.knowledge_fs_core_fakes import RecordingOperationalMetrics


class FakeRBAC:
    def __init__(self, denied_ids: set[str] | None = None) -> None:
        self.denied_ids = denied_ids or set()
        self.batch_calls: list[tuple[str, ...]] = []

    def permission_keys_by_control_space(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_ids: Sequence[str],
    ) -> dict[str, frozenset[KnowledgeFSProductPermission]]:
        _ = (tenant_id, account_id)
        self.batch_calls.append(tuple(control_space_ids))
        return {
            control_space_id: frozenset(KnowledgeFSProductPermission)
            for control_space_id in control_space_ids
            if control_space_id not in self.denied_ids
        }

    def filter_authorized_control_space_ids(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_ids: Sequence[str],
        permission: KnowledgeFSProductPermission,
    ) -> frozenset[str]:
        permissions = self.permission_keys_by_control_space(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_ids=control_space_ids,
        )
        return frozenset(
            control_space_id
            for control_space_id, permission_keys in permissions.items()
            if permission in permission_keys
        )

    def workspace_permission_allowed(
        self,
        *,
        tenant_id: str,
        account_id: str,
        permission: KnowledgeFSProductPermission,
    ) -> bool:
        _ = (tenant_id, account_id, permission)
        return True


class FakeRemote(UnavailableKnowledgeFSProductRemote):
    def __init__(self, summaries: dict[str, KnowledgeFSTechnicalSummary], *, fail: bool = False) -> None:
        self.summaries = summaries
        self.fail = fail
        self.batch_calls: list[tuple[str, ...]] = []
        self.json_calls: list[KnowledgeFSRemoteJSONRequest] = []

    @override
    def batch_space_summaries(
        self,
        *,
        namespace_id: str,
        knowledge_space_ids: tuple[str, ...],
        capability_token: str,
        trace_id: str,
    ) -> dict[str, KnowledgeFSTechnicalSummary]:
        _ = (namespace_id, trace_id)
        assert capability_token == "batch-capability"
        self.batch_calls.append(knowledge_space_ids)
        if self.fail:
            raise RuntimeError("summary service unavailable")
        return dict(self.summaries)

    @override
    def execute_json(self, request: KnowledgeFSRemoteJSONRequest) -> Never:
        self.json_calls.append(request)
        raise AssertionError("not used")


class FakeBatchCapabilities:
    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[tuple[KnowledgeFSBatchSpaceBinding, ...]] = []
        self.fail = fail

    def issue_interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        bindings: tuple[KnowledgeFSBatchSpaceBinding, ...],
        trace_id: str,
    ) -> KnowledgeFSIssuedBatchCapability:
        assert tenant_id == "tenant-1"
        assert account_id == "account-1"
        self.calls.append(bindings)
        if self.fail:
            raise RuntimeError("issuer unavailable")
        return KnowledgeFSIssuedBatchCapability(
            token="batch-capability",
            expires_at=datetime(2030, 1, 1, tzinfo=UTC),
            knowledge_space_ids=tuple(binding.knowledge_space_id for binding in bindings),
            trace_id=trace_id,
        )


class FakeCutoverGate:
    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled
        self.calls: list[str] = []

    def require_product_routes(self, *, tenant_id: str) -> None:
        self.calls.append(tenant_id)
        if not self.enabled:
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS Workspace is not cut over for product traffic")

    def require_capability_v2(self, *, tenant_id: str) -> None:
        _ = tenant_id


class UnexpectedCapabilityIssuer:
    def issue(self, request: CapabilityIssueRequest) -> Never:
        raise AssertionError(f"A private space must reject {request.actor} before signing a new capability")


@pytest.mark.parametrize(
    "visibility",
    [KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS, KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS],
)
@pytest.mark.parametrize(
    ("role", "permission", "operation_id"),
    [
        (KnowledgeFSControlSpacePermissionRole.VIEWER, KnowledgeFSProductPermission.READ, "listLogicalDocuments"),
        (KnowledgeFSControlSpacePermissionRole.VIEWER, KnowledgeFSProductPermission.QUERY, "retrieveEvidence"),
        (
            KnowledgeFSControlSpacePermissionRole.EDITOR,
            KnowledgeFSProductPermission.DOCUMENT_WRITE,
            "updateDocumentMetadata",
        ),
    ],
)
# spec: knowledge-space-settings/visibility-is-narrowed-to-the-owner-and-widened-again
# spec: knowledge-spaces/a-private-knowledge-base-is-hidden-from-other-members
# spec: knowledge-spaces/earlier-selection-under-only-me
def test_only_me_rejects_retained_member_grants(
    sqlite_session_factory: sessionmaker[Session],
    visibility: KnowledgeFSControlSpaceVisibility,
    role: KnowledgeFSControlSpacePermissionRole,
    permission: KnowledgeFSProductPermission,
    operation_id: str,
) -> None:
    with sqlite_session_factory.begin() as session:
        space = _space(visibility=visibility, key="narrowed", remote_id="space-narrowed")
        session.add(space)
        session.flush()
        space_id = space.id
        session.add_all(
            [
                TenantAccountJoin(tenant_id="tenant-1", account_id="account-1"),
                KnowledgeFSControlSpacePermission(
                    tenant_id="tenant-1", control_space_id=space_id, account_id="account-1", role=role
                ),
                KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space_id),
            ]
        )
    gate = FakeCutoverGate()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sqlite_session_factory),
        batch_capabilities=FakeBatchCapabilities(),
        cutover_gate=gate,
        remote=FakeRemote({}),
        rbac=FakeRBAC(),
    )
    control_plane = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sqlite_session_factory, SQLKnowledgeFSWorkspaceMemberPort(), KnowledgeFSRevocationCommandProducer()
        ),
        product=service,
    )
    service.authorize_control_space(
        tenant_id="tenant-1",
        account_id="account-1",
        control_space_id=space_id,
        permission=permission,
        require_active=True,
    )
    control_plane.update_visibility(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space_id,
        visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME,
    )

    # The saved member selection survives narrowing, but neither direct access nor a new
    # capability may reuse it. RBAC allows the operation, so local visibility must deny it.
    with pytest.raises(KnowledgeFSProductNotFoundError):
        service.authorize_control_space(
            tenant_id="tenant-1",
            account_id="account-1",
            control_space_id=space_id,
            permission=permission,
            require_active=True,
        )
    broker = KnowledgeFSCapabilityBroker(
        SQLAlchemyKnowledgeFSAuthorization(sqlite_session_factory),
        cutover_gate=gate,
        product=service,
        issuer=UnexpectedCapabilityIssuer(),
    )
    with pytest.raises(KnowledgeFSProductNotFoundError):
        broker.issue_interactive(
            tenant_id="tenant-1",
            account_id="account-1",
            control_space_id=space_id,
            operation_id=operation_id,
            resource_id="document-1",
        )
    with sqlite_session_factory() as session:
        narrowed = session.get(KnowledgeFSControlSpace, space_id)
        assert narrowed is not None
        assert (
            list(session.scalars(visible_control_space_statement(tenant_id="tenant-1", account_id="account-1"))) == []
        )
        assert resolve_local_roles(session, control_spaces=[narrowed], account_id="account-1") == {space_id: None}
        assert resolve_local_roles(session, control_spaces=[narrowed], account_id="owner-1") == {
            space_id: KnowledgeFSControlSpacePermissionRole.OWNER
        }
    service.authorize_control_space(
        tenant_id="tenant-1",
        account_id="owner-1",
        control_space_id=space_id,
        permission=permission,
        require_active=True,
    )

    # Restoring shared visibility must restore the saved grant without recreating members.
    control_plane.update_visibility(
        tenant_id="tenant-1",
        actor_account_id="owner-1",
        control_space_id=space_id,
        visibility=visibility,
    )
    service.authorize_control_space(
        tenant_id="tenant-1",
        account_id="account-1",
        control_space_id=space_id,
        permission=permission,
        require_active=True,
    )


def _space(
    *,
    tenant_id: str = "tenant-1",
    owner: str = "owner-1",
    visibility: KnowledgeFSControlSpaceVisibility,
    key: str,
    remote_id: str,
    state: KnowledgeFSControlSpaceState = KnowledgeFSControlSpaceState.ACTIVE,
) -> KnowledgeFSControlSpace:
    return KnowledgeFSControlSpace(
        tenant_id=tenant_id,
        owner_account_id=owner,
        provisioning_key=key,
        knowledge_space_id=remote_id,
        state=state,
        visibility=visibility,
    )


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
def test_list_filters_locally_then_fetches_one_explicit_authorized_batch(sqlite_session: Session) -> None:
    owner = _space(
        owner="account-1",
        visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME,
        key="owner",
        remote_id="space-owner",
    )
    owner.icon_background = "#FCE7F6"
    all_team = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="all",
        remote_id="space-all",
    )
    partial = _space(
        visibility=KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS,
        key="partial",
        remote_id="space-partial",
    )
    hidden = _space(
        visibility=KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS,
        key="hidden",
        remote_id="space-hidden",
    )
    cross_tenant = _space(
        tenant_id="tenant-2",
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="cross",
        remote_id="space-cross",
    )
    sqlite_session.add_all([owner, all_team, partial, hidden, cross_tenant])
    sqlite_session.flush()
    sqlite_session.add(
        KnowledgeFSControlSpacePermission(
            tenant_id="tenant-1",
            control_space_id=partial.id,
            account_id="account-1",
            role=KnowledgeFSControlSpacePermissionRole.VIEWER,
        )
    )
    sqlite_session.add_all(
        [
            AppKnowledgeFSSpaceJoin(
                tenant_id="tenant-1",
                control_space_id=owner.id,
                app_id="app-1",
                join_type=KnowledgeFSAppSpaceJoinType.AGENT,
            ),
            AppKnowledgeFSSpaceJoin(
                tenant_id="tenant-1",
                control_space_id=owner.id,
                app_id="app-1",
                join_type=KnowledgeFSAppSpaceJoinType.WORKFLOW,
            ),
            AppKnowledgeFSSpaceJoin(
                tenant_id="tenant-1",
                control_space_id=owner.id,
                app_id="app-revoked",
                join_type=KnowledgeFSAppSpaceJoinType.AGENT,
                status=KnowledgeFSAppSpaceJoinStatus.REVOKED,
            ),
            AppKnowledgeFSSpaceJoin(
                tenant_id="tenant-1",
                control_space_id=all_team.id,
                app_id="app-2",
                join_type=KnowledgeFSAppSpaceJoinType.AGENT,
            ),
            AppKnowledgeFSSpaceJoin(
                tenant_id="tenant-1",
                control_space_id=hidden.id,
                app_id="app-hidden",
                join_type=KnowledgeFSAppSpaceJoinType.AGENT,
            ),
        ]
    )
    sqlite_session.commit()
    summary = KnowledgeFSTechnicalSummary(
        knowledge_space_id="space-owner",
        revision=1,
        name="Owner space",
        slug="owner-space",
    )
    remote = FakeRemote({"space-owner": summary, "space-hidden": summary})
    batch_capabilities = FakeBatchCapabilities()
    rbac = FakeRBAC()
    metrics = RecordingOperationalMetrics()
    clock = iter((10.0, 10.25))
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=rbac,
        metrics=metrics,
        clock=lambda: next(clock),
    )

    app_binding_selects = 0

    def count_app_binding_selects(*args: object) -> None:
        nonlocal app_binding_selects
        if "app_knowledge_fs_space_joins" in str(args[2]):
            app_binding_selects += 1

    engine = sqlite_session.get_bind()
    event.listen(engine, "before_cursor_execute", count_app_binding_selects)
    try:
        response = service.list_spaces(tenant_id="tenant-1", account_id="account-1", page=1, limit=20)
    finally:
        event.remove(engine, "before_cursor_execute", count_app_binding_selects)

    returned_ids = {item.control_space_id for item in response.data}
    assert returned_ids == {owner.id, all_team.id, partial.id}
    assert app_binding_selects == 1
    linked_apps = {item.control_space_id: item.linked_apps for item in response.data}
    assert linked_apps == {owner.id: 1, all_team.id: 1, partial.id: 0}
    assert len(rbac.batch_calls) == 1
    assert len(remote.batch_calls) == 1
    assert {binding.knowledge_space_id for binding in batch_capabilities.calls[0]} == {
        "space-owner",
        "space-all",
        "space-partial",
    }
    assert set(remote.batch_calls[0]) == {"space-owner", "space-all", "space-partial"}
    assert "space-hidden" not in remote.batch_calls[0]
    assert "space-cross" not in remote.batch_calls[0]
    statuses = {item.knowledge_space_id: item.technical_status for item in response.data}
    assert statuses["space-owner"] == "available"
    assert statuses["space-all"] == "unavailable"
    assert statuses["space-partial"] == "unavailable"
    owner_item = next(item for item in response.data if item.control_space_id == owner.id)
    assert owner_item.technical_summary is not None
    assert owner_item.technical_summary.icon_background == "#FCE7F6"
    permission_keys = {item.knowledge_space_id: set(item.permission_keys) for item in response.data}
    assert KnowledgeFSProductPermission.EDIT in permission_keys["space-owner"]
    assert permission_keys["space-all"] == {
        KnowledgeFSProductPermission.READ,
        KnowledgeFSProductPermission.QUERY,
    }
    assert permission_keys["space-partial"] == {
        KnowledgeFSProductPermission.READ,
        KnowledgeFSProductPermission.QUERY,
    }
    assert metrics.batch_statuses[-1] == (0.25, 2, "degraded", 3, 1)
    assert "tenant-1" not in str(metrics.batch_statuses)


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
# spec: knowledge-spaces/listing-after-deletion-was-confirmed
def test_list_excludes_deleting_and_deleted_spaces_before_authorization(sqlite_session: Session) -> None:
    active = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="active",
        remote_id="space-active",
    )
    deleting = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="deleting",
        remote_id="space-deleting",
        state=KnowledgeFSControlSpaceState.DELETING,
    )
    deleted = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="deleted",
        remote_id="space-deleted",
        state=KnowledgeFSControlSpaceState.DELETED,
    )
    sqlite_session.add_all([active, deleting, deleted])
    sqlite_session.commit()
    remote = FakeRemote({})
    batch_capabilities = FakeBatchCapabilities()
    rbac = FakeRBAC()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=rbac,
    )

    response = service.list_spaces(tenant_id="tenant-1", account_id="account-1", page=1, limit=20)

    assert [item.control_space_id for item in response.data] == [active.id]
    assert rbac.batch_calls == [(active.id,)]
    assert batch_capabilities.calls == [(KnowledgeFSBatchSpaceBinding(active.id, "space-active"),)]
    assert remote.batch_calls == [("space-active",)]


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
def test_list_restricted_to_ids_returns_only_those_the_member_can_see(sqlite_session: Session) -> None:
    shared = _space(visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS, key="shared", remote_id="space-a")
    other = _space(visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS, key="other", remote_id="space-b")
    hidden = _space(visibility=KnowledgeFSControlSpaceVisibility.PARTIAL_MEMBERS, key="hidden", remote_id="space-c")
    sqlite_session.add_all([shared, other, hidden])
    sqlite_session.commit()
    rbac = FakeRBAC()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=FakeBatchCapabilities(),
        cutover_gate=FakeCutoverGate(),
        remote=FakeRemote({}),
        rbac=rbac,
    )

    def listed(ids: list[str] | None) -> list[str]:
        response = service.list_spaces(
            tenant_id="tenant-1", account_id="account-1", page=1, limit=20, control_space_ids=ids
        )
        assert response.has_more is False
        return sorted(item.control_space_id for item in response.data)

    # Only the ids asked for, and of those only what the member may see.
    assert listed([shared.id, hidden.id, "00000000-0000-7000-8000-00000000ffff"]) == [shared.id]
    assert rbac.batch_calls[-1] == (shared.id,)
    assert listed([]) == []
    assert listed(None) == sorted([shared.id, other.id])


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
# spec: knowledge-spaces/non-member-probes-a-knowledge-base-by-id
def test_detail_conceals_unauthorized_space_without_remote_io(sqlite_session: Session) -> None:
    hidden = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME,
        key="hidden",
        remote_id="space-hidden",
    )
    sqlite_session.add(hidden)
    sqlite_session.commit()
    remote = FakeRemote({})
    batch_capabilities = FakeBatchCapabilities()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=FakeRBAC(),
    )

    with pytest.raises(KnowledgeFSProductNotFoundError):
        service.get_space(tenant_id="tenant-1", account_id="account-1", control_space_id=hidden.id)

    assert remote.batch_calls == []
    assert batch_capabilities.calls == []


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
# spec: knowledge-spaces/member-without-a-role-in-a-team-visible-knowledge-base
# spec: knowledge-spaces/viewer-attempts-a-write
def test_visible_read_only_space_rejects_document_writes_as_forbidden(sqlite_session: Session) -> None:
    visible = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="visible-read-only",
        remote_id="space-visible-read-only",
    )
    sqlite_session.add(visible)
    sqlite_session.commit()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=FakeBatchCapabilities(),
        cutover_gate=FakeCutoverGate(),
        remote=FakeRemote({}),
        rbac=FakeRBAC(),
    )

    with pytest.raises(PermissionError):
        service.authorize_control_space(
            tenant_id="tenant-1",
            account_id="account-1",
            control_space_id=visible.id,
            permission=KnowledgeFSProductPermission.DOCUMENT_WRITE,
            require_active=True,
        )


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
# spec: knowledge-spaces/inaccessible-knowledge-bases-do-not-shorten-a-page
def test_list_applies_rbac_before_pagination(sqlite_session: Session) -> None:
    spaces = [
        _space(
            visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
            key=f"key-{index}",
            remote_id=f"space-{index}",
        )
        for index in range(2)
    ]
    sqlite_session.add_all(spaces)
    sqlite_session.commit()
    denied_first_id = max(space.id for space in spaces)
    remote = FakeRemote({})
    batch_capabilities = FakeBatchCapabilities()
    rbac = FakeRBAC({denied_first_id})
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=rbac,
    )

    response = service.list_spaces(tenant_id="tenant-1", account_id="account-1", page=1, limit=1)

    assert len(response.data) == 1
    assert response.data[0].control_space_id != denied_first_id
    assert response.has_more is False
    assert set(rbac.batch_calls[0]) == {space.id for space in spaces}
    assert remote.batch_calls == [(response.data[0].knowledge_space_id,)]
    knowledge_space_id = response.data[0].knowledge_space_id
    assert knowledge_space_id is not None
    assert batch_capabilities.calls == [
        (KnowledgeFSBatchSpaceBinding(response.data[0].control_space_id, knowledge_space_id),)
    ]


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
def test_list_filters_by_creator_before_authorization_pagination_and_remote_io(sqlite_session: Session) -> None:
    other_creator = _space(
        owner="owner-1",
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="other-creator",
        remote_id="space-other-creator",
    )
    matching_spaces = [
        _space(
            owner="owner-2",
            visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
            key=f"matching-{index}",
            remote_id=f"space-matching-{index}",
        )
        for index in range(2)
    ]
    sqlite_session.add_all([other_creator, *matching_spaces])
    sqlite_session.commit()
    remote = FakeRemote({})
    batch_capabilities = FakeBatchCapabilities()
    rbac = FakeRBAC()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=rbac,
    )

    response = service.list_spaces(
        tenant_id="tenant-1",
        account_id="account-1",
        page=1,
        limit=1,
        creator_ids=["owner-2"],
    )

    matching_ids = {space.id for space in matching_spaces}
    assert len(response.data) == 1
    assert response.data[0].control_space_id in matching_ids
    assert response.has_more is True
    assert set(rbac.batch_calls[0]) == matching_ids
    assert other_creator.id not in rbac.batch_calls[0]
    assert remote.batch_calls == [(response.data[0].knowledge_space_id,)]


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
def test_list_filters_by_remote_summary_before_pagination(sqlite_session: Session) -> None:
    matching_spaces = [
        _space(
            visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
            key=f"support-{index}",
            remote_id=f"space-support-{index}",
        )
        for index in range(2)
    ]
    nonmatching = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="engineering",
        remote_id="space-engineering",
    )
    sqlite_session.add_all([*matching_spaces, nonmatching])
    sqlite_session.commit()
    summaries = {
        space.knowledge_space_id: KnowledgeFSTechnicalSummary(
            knowledge_space_id=space.knowledge_space_id,
            revision=1,
            name=f"Customer Support {index}",
            slug=f"customer-support-{index}",
        )
        for index, space in enumerate(matching_spaces)
        if space.knowledge_space_id is not None
    }
    summaries["space-engineering"] = KnowledgeFSTechnicalSummary(
        knowledge_space_id="space-engineering",
        revision=1,
        name="Engineering handbook",
        slug="engineering-handbook",
    )
    remote = FakeRemote(summaries)
    batch_capabilities = FakeBatchCapabilities()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=FakeRBAC(),
    )

    response = service.list_spaces(
        tenant_id="tenant-1",
        account_id="account-1",
        page=1,
        limit=1,
        query="CUSTOMER SUPPORT",
    )

    assert len(response.data) == 1
    assert response.data[0].control_space_id in {space.id for space in matching_spaces}
    assert response.has_more is True
    assert set(remote.batch_calls[0]) == {
        "space-support-0",
        "space-support-1",
        "space-engineering",
    }


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
def test_search_surfaces_remote_summary_failure_instead_of_returning_empty(sqlite_session: Session) -> None:
    space = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="support",
        remote_id="space-support",
    )
    sqlite_session.add(space)
    sqlite_session.commit()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=FakeBatchCapabilities(),
        cutover_gate=FakeCutoverGate(),
        remote=FakeRemote({}, fail=True),
        rbac=FakeRBAC(),
    )

    with pytest.raises(KnowledgeFSProductRemoteError, match="summaries are unavailable"):
        service.list_spaces(
            tenant_id="tenant-1",
            account_id="account-1",
            page=1,
            limit=20,
            query="support",
        )


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
def test_search_rejects_incomplete_remote_summaries(sqlite_session: Session) -> None:
    space = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="support",
        remote_id="space-support",
    )
    sqlite_session.add(space)
    sqlite_session.commit()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=FakeBatchCapabilities(),
        cutover_gate=FakeCutoverGate(),
        remote=FakeRemote({}),
        rbac=FakeRBAC(),
    )

    with pytest.raises(KnowledgeFSProductRemoteError, match="summaries are incomplete"):
        service.list_spaces(
            tenant_id="tenant-1",
            account_id="account-1",
            page=1,
            limit=20,
            query="support",
        )


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
def test_search_fetches_large_bounded_candidate_sets_in_batches(sqlite_session: Session) -> None:
    spaces = [
        _space(
            visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
            key=f"support-{index}",
            remote_id=f"space-support-{index}",
        )
        for index in range(201)
    ]
    sqlite_session.add_all(spaces)
    sqlite_session.commit()
    summaries = {
        space.knowledge_space_id: KnowledgeFSTechnicalSummary(
            knowledge_space_id=space.knowledge_space_id,
            revision=1,
            name=f"Support {index}",
            slug=f"support-{index}",
        )
        for index, space in enumerate(spaces)
        if space.knowledge_space_id is not None
    }
    remote = FakeRemote(summaries)
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=FakeBatchCapabilities(),
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=FakeRBAC(),
    )

    response = service.list_spaces(
        tenant_id="tenant-1",
        account_id="account-1",
        page=1,
        limit=20,
        query="support",
    )

    assert len(response.data) == 20
    assert response.has_more is True
    assert sorted(len(batch) for batch in remote.batch_calls) == [1, 100, 100]


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
# spec: knowledge-spaces/search-across-too-many-knowledge-bases
def test_search_rejects_candidate_sets_above_the_remote_io_bound(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    spaces = [
        _space(
            visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
            key=f"support-{index}",
            remote_id=f"space-support-{index}",
        )
        for index in range(2)
    ]
    sqlite_session.add_all(spaces)
    sqlite_session.commit()
    remote = FakeRemote({})
    batch_capabilities = FakeBatchCapabilities()
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=FakeRBAC(),
    )
    monkeypatch.setattr(product_service_module, "_MAX_SEARCH_CANDIDATES", 1)

    with pytest.raises(KnowledgeFSOperationUnavailableError, match="bounded authorized candidate limit"):
        service.list_spaces(
            tenant_id="tenant-1",
            account_id="account-1",
            page=1,
            limit=20,
            query="support",
        )

    assert batch_capabilities.calls == []
    assert remote.batch_calls == []


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission, AppKnowledgeFSSpaceJoin)],
    indirect=True,
)
def test_list_fails_closed_without_remote_io_when_batch_capability_cannot_be_issued(
    sqlite_session: Session,
) -> None:
    space = _space(
        visibility=KnowledgeFSControlSpaceVisibility.ALL_TEAM_MEMBERS,
        key="capability-failure",
        remote_id="space-1",
    )
    sqlite_session.add(space)
    sqlite_session.commit()
    summary = KnowledgeFSTechnicalSummary(
        knowledge_space_id="space-1",
        revision=1,
        name="Space",
        slug="space",
    )
    remote = FakeRemote({"space-1": summary})
    batch_capabilities = FakeBatchCapabilities(fail=True)
    metrics = RecordingOperationalMetrics()
    clock = iter((20.0, 20.5))
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=FakeCutoverGate(),
        remote=remote,
        rbac=FakeRBAC(),
        metrics=metrics,
        clock=lambda: next(clock),
    )

    response = service.list_spaces(tenant_id="tenant-1", account_id="account-1", page=1, limit=20)

    assert response.data[0].technical_status == "unavailable"
    assert len(batch_capabilities.calls) == 1
    assert remote.batch_calls == []
    assert metrics.batch_statuses[-1] == (0.5, 1, "failed", 1, 0)


@pytest.mark.parametrize(
    "sqlite_session",
    [(KnowledgeFSControlSpace, KnowledgeFSControlSpacePermission)],
    indirect=True,
)
def test_list_rejects_an_uncutover_workspace_before_product_or_remote_io(sqlite_session: Session) -> None:
    remote = FakeRemote({})
    batch_capabilities = FakeBatchCapabilities()
    cutover_gate = FakeCutoverGate(enabled=False)
    service = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sessionmaker(bind=sqlite_session.get_bind(), expire_on_commit=False)),
        batch_capabilities=batch_capabilities,
        cutover_gate=cutover_gate,
        remote=remote,
        rbac=FakeRBAC(),
    )

    with pytest.raises(KnowledgeFSOperationUnavailableError, match="not cut over"):
        service.list_spaces(tenant_id="tenant-1", account_id="account-1", page=1, limit=20)

    assert cutover_gate.calls == ["tenant-1"]
    assert batch_capabilities.calls == []
    assert remote.batch_calls == []


def test_removed_owner_cannot_enable_external_channels_after_authorization(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    from models.knowledge_fs import KnowledgeFSExternalAccessPolicy
    from repositories.knowledge_fs.membership_changes import (
        KnowledgeFSWorkspaceMembershipChange,
        apply_workspace_membership_change,
    )
    from services.knowledge_fs.product_dto import KnowledgeFSExternalAccessPayload
    from services.knowledge_fs.workspace_members import AccessChangedError

    with sqlite_session_factory.begin() as session:
        space = _space(visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME, key="transfer", remote_id="remote")
        space_id = space.id
        session.add_all(
            [
                space,
                KnowledgeFSControlSpacePermission(
                    tenant_id="tenant-1",
                    control_space_id=space_id,
                    account_id="owner-1",
                    role=KnowledgeFSControlSpacePermissionRole.OWNER,
                ),
                KnowledgeFSAuthorizationRevision(tenant_id="tenant-1", control_space_id=space_id),
                KnowledgeFSExternalAccessPolicy(
                    tenant_id="tenant-1", control_space_id=space_id, service_api_enabled=False
                ),
            ]
        )
    product = KnowledgeFSProductService(
        SQLAlchemyProductSpaces(sqlite_session_factory),
        batch_capabilities=FakeBatchCapabilities(),
        cutover_gate=FakeCutoverGate(),
        remote=FakeRemote({}),
        rbac=FakeRBAC(),
    )

    class RemovingOwner:
        def authorize_control_space(
            self, *, tenant_id: str, account_id: str, control_space_id: str, permission: KnowledgeFSProductPermission
        ) -> object:
            result = product.authorize_control_space(
                tenant_id=tenant_id, account_id=account_id, control_space_id=control_space_id, permission=permission
            )
            with sqlite_session_factory.begin() as writer:
                apply_workspace_membership_change(
                    session=writer,
                    tenant_id=tenant_id,
                    actor_account_id="owner-2",
                    account_ids=(account_id,),
                    change=KnowledgeFSWorkspaceMembershipChange.MEMBER_REMOVED,
                    removed_account_id=account_id,
                    replacement_owner_account_id="owner-2",
                )
            return result

    service = KnowledgeFSControlPlaneService(
        SQLAlchemyControlSpaceAccess(
            sqlite_session_factory, SQLKnowledgeFSWorkspaceMemberPort(), KnowledgeFSRevocationCommandProducer()
        ),
        product=RemovingOwner(),
    )
    with pytest.raises(AccessChangedError):
        service.update_external_access(
            tenant_id="tenant-1",
            actor_account_id="owner-1",
            control_space_id=space_id,
            payload=KnowledgeFSExternalAccessPayload(
                service_api_enabled=True, agent_enabled=False, workflow_enabled=False
            ),
        )
    with sqlite_session_factory() as session:
        assert session.get_one(KnowledgeFSControlSpace, space_id).owner_account_id == "owner-2"
        policy = session.scalars(select(KnowledgeFSExternalAccessPolicy)).one()
        assert not policy.service_api_enabled
        assert policy.updated_by_account_id != "owner-1"


def test_rbac_releases_connections_and_stale_tag_write_is_refused(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    from models.enums import TagType
    from models.knowledge_fs import KnowledgeFSSpaceTagBinding
    from models.model import Tag
    from services.knowledge_fs.space_tag_service import KnowledgeFSSpaceTagService
    from services.knowledge_fs.workspace_members import AccessChangedError

    with sqlite_session_factory.begin() as session:
        space = _space(visibility=KnowledgeFSControlSpaceVisibility.ONLY_ME, key="key", remote_id="remote")
        tag = Tag(name="tag", type=TagType.KNOWLEDGE, tenant_id="tenant-1", created_by="owner-1")
        session.add_all(
            [space, tag, KnowledgeFSAuthorizationRevision(tenant_id=space.tenant_id, control_space_id=space.id)]
        )
        engine = session.get_bind()
        space_id, tag_id = space.id, tag.id
    checked_out = 0

    def checkout(*_args: object) -> None:
        nonlocal checked_out
        checked_out += 1

    def checkin(*_args: object) -> None:
        nonlocal checked_out
        checked_out -= 1

    counts: list[int] = []

    class CheckingRBAC(FakeRBAC):
        change = False

        @override
        def permission_keys_by_control_space(
            self, *, tenant_id: str, account_id: str, control_space_ids: Sequence[str]
        ) -> dict[str, frozenset[KnowledgeFSProductPermission]]:
            counts.append(checked_out)
            if self.change:
                with sqlite_session_factory.begin() as writer:
                    revision = writer.scalar(
                        select(KnowledgeFSAuthorizationRevision).where(
                            KnowledgeFSAuthorizationRevision.control_space_id == space_id
                        )
                    )
                    assert revision is not None
                    revision.membership_epoch += 1
            return super().permission_keys_by_control_space(
                tenant_id=tenant_id, account_id=account_id, control_space_ids=control_space_ids
            )

    store = SQLAlchemyProductSpaces(sqlite_session_factory)
    rbac = CheckingRBAC()
    product = KnowledgeFSProductService(
        store,
        batch_capabilities=FakeBatchCapabilities(),
        cutover_gate=FakeCutoverGate(),
        remote=FakeRemote({}),
        rbac=rbac,
    )
    tags = KnowledgeFSSpaceTagService(store, product=product)
    event.listen(engine, "checkout", checkout)
    event.listen(engine, "checkin", checkin)
    try:
        product.list_spaces(tenant_id="tenant-1", account_id="owner-1", page=1, limit=10)
        tags.list_tags(tenant_id="tenant-1", account_id="owner-1", control_space_id=space_id)
        tags.replace_tags(tenant_id="tenant-1", account_id="owner-1", control_space_id=space_id, tag_ids=[tag_id])
        rbac.change = True
        with pytest.raises(AccessChangedError):
            tags.replace_tags(tenant_id="tenant-1", account_id="owner-1", control_space_id=space_id, tag_ids=[])
    finally:
        event.remove(engine, "checkout", checkout)
        event.remove(engine, "checkin", checkin)
    assert counts == [0, 0, 0, 0]
    with sqlite_session_factory() as reader:
        assert reader.scalar(select(KnowledgeFSSpaceTagBinding.tag_id)) == tag_id
