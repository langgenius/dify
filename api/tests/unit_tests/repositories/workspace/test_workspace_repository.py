from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from functools import partial
from hashlib import sha256
from unittest.mock import Mock, create_autospec

import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from models.human_input_v2 import HumanInputContactIdentity
from models.knowledge_fs import (
    KnowledgeFSAuthorizationRevision,
    KnowledgeFSCapabilityIssuanceAudit,
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
    KnowledgeFSLifecycleOutbox,
)
from repositories.workspace.workspace_repository import WorkspaceMemberRemovalRepository, WorkspaceRepository
from services.enterprise.base import EnterpriseRequest
from services.errors.base import NoPermissionError, PersistenceCommitOutcomeUnknownError
from services.errors.workspace import (
    WorkspaceAlreadyHasOwnerError,
    WorkspaceNotFoundError,
    WorkspaceNotLinkedError,
    WorkspaceOwnerNotFoundError,
)
from services.workspace.contracts import (
    EffectiveCreditPool,
    WorkspaceActivation,
    WorkspaceCreation,
    WorkspaceCustomConfig,
    WorkspaceFeatures,
    WorkspaceMemberRecord,
    WorkspaceMemberRole,
    WorkspaceMemberRoleSubject,
)
from services.workspace.gateways import DeploymentWorkspaceMemberRoleResolver
from services.workspace.inner_command_service import (
    InnerWorkspaceMemberAddInput,
    InnerWorkspaceMemberBatchDeleteInput,
    InnerWorkspaceMemberConflictError,
    InnerWorkspaceMemberNotFoundError,
    InnerWorkspaceMemberUpdateInput,
    InnerWorkspaceNotFoundError,
    InnerWorkspaceOwnershipTransferInput,
    InnerWorkspaceUpdateInput,
)
from services.workspace.inner_query_service import (
    InnerWorkspaceMemberSearchParams,
    InnerWorkspaceSearchParams,
)
from services.workspace.member_service import WorkspaceMemberQueryService
from services.workspace.service import (
    WorkspaceFeatureGateway,
    WorkspaceLogoGateway,
    WorkspaceQueryService,
    WorkspaceService,
)
from tests.helpers.unit.model_factories import make_upload_file
from tests.helpers.unit.rbac_fakes import RBACTransport
from tests.helpers.unit.services.knowledge_fs_fakes import claims_summary, revoke_payload


def make_account(
    account_id: str,
    *,
    status: AccountStatus,
    created_at: datetime,
) -> Account:
    account = Account(
        name=f"Member {account_id}",
        email=f"{account_id}@example.com",
        avatar=f"{account_id}.png",
        status=status,
    )
    account.id = account_id
    account.last_login_at = created_at
    account.last_active_at = created_at
    account.created_at = created_at
    return account


def make_tenant(tenant_id: str) -> Tenant:
    tenant = Tenant(name=f"Workspace {tenant_id}")
    tenant.id = tenant_id
    return tenant


class TestWorkspaceMembersCases:
    @staticmethod
    def test_owner_transfer_commits_with_expired_batch_summary_audit_and_revokes_space_grants(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        workspace = make_tenant("workspace-1")
        old_owner_id = "old-owner"
        new_owner_id = "new-owner"
        spaces = [
            KnowledgeFSControlSpace(
                tenant_id=workspace.id,
                owner_account_id=old_owner_id,
                provisioning_key=f"owner-transfer-{index}",
                knowledge_space_id=f"10000000-0000-4000-8000-00000000000{index}",
                state=KnowledgeFSControlSpaceState.ACTIVE,
            )
            for index in (1, 2)
        ]
        batch_claims = claims_summary(
            tenant_id=workspace.id,
            control_space_id=spaces[0].id,
            grant_id=f"account:{old_owner_id}:batch:summary-digest",
            subject=f"dify-account:{old_owner_id}",
            caller_kind="interactive",
        )
        batch_claims["operation_id"] = "batchKnowledgeSpaceProductSummaries"
        batch_claims["action"] = "knowledge_spaces.status.batch"
        batch_claims["resource_type"] = "namespace"
        batch_claims["resource_id"] = workspace.id
        batch_claims["content_scope_ids"] = [space.knowledge_space_id for space in spaces if space.knowledge_space_id]
        batch_claims["expires_at"] = "2020-01-01T00:00:00Z"
        grants = (
            (spaces[0], old_owner_id, "20000000-0000-4000-8000-000000000001"),
            (spaces[1], new_owner_id, "20000000-0000-4000-8000-000000000002"),
        )
        with sqlite_session_factory.begin() as session:
            session.add_all(
                [
                    workspace,
                    make_account(old_owner_id, status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1)),
                    make_account(new_owner_id, status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1)),
                    TenantAccountJoin(tenant_id=workspace.id, account_id=old_owner_id, role=TenantAccountRole.OWNER),
                    TenantAccountJoin(tenant_id=workspace.id, account_id=new_owner_id, role=TenantAccountRole.NORMAL),
                    *spaces,
                    *(
                        KnowledgeFSAuthorizationRevision(tenant_id=workspace.id, control_space_id=space.id)
                        for space in spaces
                    ),
                    KnowledgeFSCapabilityIssuanceAudit(
                        tenant_id=workspace.id,
                        control_space_id=spaces[0].id,
                        trace_id="trace-batch-summary",
                        jti_hash=f"sha256:{sha256(b'batch-summary').hexdigest()}",
                        claims_summary=batch_claims,
                    ),
                    *(
                        KnowledgeFSCapabilityIssuanceAudit(
                            tenant_id=workspace.id,
                            control_space_id=space.id,
                            trace_id=f"trace-{grant_id}",
                            jti_hash=f"sha256:{sha256(grant_id.encode()).hexdigest()}",
                            claims_summary=claims_summary(
                                tenant_id=workspace.id,
                                control_space_id=space.id,
                                grant_id=grant_id,
                                subject=f"dify-account:{account_id}",
                                caller_kind="interactive",
                            ),
                        )
                        for space, account_id, grant_id in grants
                    ),
                ]
            )

        WorkspaceRepository(sqlite_session_factory).update_member_role(
            workspace_id=workspace.id,
            account_id=new_owner_id,
            role=TenantAccountRole.OWNER,
            actor_account_id=old_owner_id,
        )

        with sqlite_session_factory() as session:
            roles = {
                membership.account_id: membership.role
                for membership in session.scalars(
                    select(TenantAccountJoin).where(TenantAccountJoin.tenant_id == workspace.id)
                )
            }
            revisions = {
                revision.control_space_id: revision
                for revision in session.scalars(
                    select(KnowledgeFSAuthorizationRevision).where(
                        KnowledgeFSAuthorizationRevision.tenant_id == workspace.id
                    )
                )
            }
            commands = tuple(session.scalars(select(KnowledgeFSLifecycleOutbox)))
            audit_count = len(tuple(session.scalars(select(KnowledgeFSCapabilityIssuanceAudit))))

        assert roles == {old_owner_id: TenantAccountRole.NORMAL, new_owner_id: TenantAccountRole.OWNER}
        assert {space.id: revisions[space.id].membership_epoch for space in spaces} == {space.id: 1 for space in spaces}
        assert {space.id: revisions[space.id].revoke_sequence for space in spaces} == {space.id: 1 for space in spaces}
        assert {(command.control_space_id, revoke_payload(command)["grant_id"]) for command in commands} == {
            (space.id, grant_id) for space, _, grant_id in grants
        }
        assert {revoke_payload(command)["reason_code"] for command in commands} == {"workspace_role_changed"}
        assert audit_count == 3

    @staticmethod
    def test_rbac_profile_batch_filters_requested_ids_and_workspace(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add_all([make_tenant("workspace"), make_tenant("other")])
            for account_id, workspace in [("member", "workspace"), ("unrequested", "workspace"), ("foreign", "other")]:
                session.add(make_account(account_id, status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1)))
                session.add(
                    TenantAccountJoin(tenant_id=workspace, account_id=account_id, role=TenantAccountRole.NORMAL)
                )

        repository = WorkspaceRepository(sqlite_session_factory)
        members = repository.list_for_workspace("workspace", account_ids=["member", "foreign", "missing"])
        assert [member.id for member in members] == ["member"]
        assert members[0].email == "member@example.com"
        assert repository.list_for_workspace("workspace", account_ids=[]) == ()

    @staticmethod
    def test_list_for_workspace_uses_join_membership_and_preserves_account_lifecycle(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        created_at = datetime(2026, 1, 1)
        active = make_account("active", status=AccountStatus.ACTIVE, created_at=created_at)
        uninitialized = make_account("uninitialized", status=AccountStatus.UNINITIALIZED, created_at=created_at)
        pending = make_account("pending", status=AccountStatus.PENDING, created_at=created_at)
        banned = make_account("banned", status=AccountStatus.BANNED, created_at=created_at)
        closed = make_account("closed", status=AccountStatus.CLOSED, created_at=created_at)
        other_workspace_member = make_account("other", status=AccountStatus.ACTIVE, created_at=created_at)
        unjoined = make_account("unjoined", status=AccountStatus.ACTIVE, created_at=created_at)
        workspace = make_tenant("workspace-1")
        other_workspace = make_tenant("workspace-2")

        with sqlite_session_factory() as session:
            session.add_all(
                [
                    workspace,
                    other_workspace,
                    active,
                    uninitialized,
                    pending,
                    banned,
                    closed,
                    other_workspace_member,
                    unjoined,
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=active.id,
                        role=TenantAccountRole.OWNER,
                    ),
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=uninitialized.id,
                        role=TenantAccountRole.NORMAL,
                    ),
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=pending.id,
                        role=TenantAccountRole.NORMAL,
                    ),
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=banned.id,
                        role=TenantAccountRole.ADMIN,
                    ),
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=closed.id,
                        role=TenantAccountRole.EDITOR,
                    ),
                    TenantAccountJoin(
                        tenant_id=other_workspace.id,
                        account_id=other_workspace_member.id,
                        role=TenantAccountRole.ADMIN,
                    ),
                ]
            )
            session.commit()

        result = WorkspaceRepository(sqlite_session_factory).list_for_workspace(workspace.id)

        by_id = {member.id: member for member in result}
        assert set(by_id) == {"active", "uninitialized", "pending", "banned", "closed"}
        assert by_id["active"] == WorkspaceMemberRecord(
            id=active.id,
            name=active.name,
            email=active.email,
            avatar=active.avatar,
            last_login_at=created_at,
            last_active_at=created_at,
            created_at=created_at,
            status=AccountStatus.ACTIVE.value,
            legacy_role=TenantAccountRole.OWNER.value,
        )
        assert by_id["uninitialized"].status == AccountStatus.UNINITIALIZED.value
        assert by_id["pending"].status == AccountStatus.PENDING.value
        assert by_id["pending"].legacy_role == TenantAccountRole.NORMAL.value
        assert by_id["banned"].status == AccountStatus.BANNED.value
        assert by_id["closed"].status == AccountStatus.CLOSED.value

    @staticmethod
    def test_list_for_workspace_returns_empty_tuple_without_membership(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory() as session:
            session.add(make_tenant("workspace-1"))
            session.commit()

        result = WorkspaceRepository(sqlite_session_factory).list_for_workspace("workspace-1")

        assert result == ()

    @staticmethod
    def test_dataset_operators_are_filtered_by_sql_within_workspace(
        sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine
    ) -> None:
        workspace = make_tenant("workspace-1")
        other = make_tenant("workspace-2")
        created_at = datetime(2026, 1, 1)
        with sqlite_session_factory.begin() as session:
            session.add_all([workspace, other])
            for account_id, tenant_id, role in [
                ("operator", workspace.id, TenantAccountRole.DATASET_OPERATOR),
                ("editor", workspace.id, TenantAccountRole.EDITOR),
                ("foreign-operator", other.id, TenantAccountRole.DATASET_OPERATOR),
            ]:
                session.add(make_account(account_id, status=AccountStatus.ACTIVE, created_at=created_at))
                session.add(TenantAccountJoin(account_id=account_id, tenant_id=tenant_id, role=role))

        queries: list[str] = []

        def capture_sql(_connection, _cursor, statement: str, _parameters, _context, _executemany) -> None:
            queries.append(statement)

        event.listen(sqlite_engine, "before_cursor_execute", capture_sql)
        try:
            records = WorkspaceRepository(sqlite_session_factory).list_for_workspace(
                workspace.id, role=TenantAccountRole.DATASET_OPERATOR
            )
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", capture_sql)

        assert [record.id for record in records] == ["operator"]
        assert len(queries) == 1
        assert "tenant_account_joins.role =" in queries[0].partition("WHERE")[2]

    @staticmethod
    def test_member_pages_scope_search_and_resolve_only_page_roles(
        sqlite_session_factory: sessionmaker[Session],
        config_overrides: Callable[..., None],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add_all([make_tenant("workspace"), make_tenant("other")])
            for member_id, tenant_id in [("a", "workspace"), ("b", "workspace"), ("c", "other")]:
                account = make_account(member_id, status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1))
                if member_id == "a":
                    account.status = AccountStatus.PENDING
                account.name = "Same_100%"
                session.add_all(
                    [
                        account,
                        TenantAccountJoin(tenant_id=tenant_id, account_id=member_id, role=TenantAccountRole.NORMAL),
                    ]
                )

        repo = WorkspaceRepository(sqlite_session_factory)
        config_overrides(RBAC_ENABLED=True)
        transport = RBACTransport()
        monkeypatch.setattr(EnterpriseRequest, "send_inner_rbac_request", transport.send)
        service = WorkspaceMemberQueryService(members=repo, roles=DeploymentWorkspaceMemberRoleResolver())
        members, total, pending_total = service.list_current_page(
            RequestContext("request", None, "actor", "workspace"), page=2, limit=1, keyword="sAME_100%", language="zh"
        )
        assert (total, pending_total) == (2, 1)
        assert [member.id for member in members] == ["b"]
        request = transport.only_request
        assert (request.tenant_id, request.account_id) == ("workspace", "actor")
        assert request.json == {"member_ids": ["b"]}
        assert request.params == {"language": "zh"}
        assert repo.member_page("workspace", page=1, limit=1, keyword="B@EXAMPLE").members[0].id == "b"
        assert repo.member_page("workspace", page=1, limit=1, keyword="Same%100").total == 0
        beyond = repo.member_page("workspace", page=3, limit=1, keyword="")
        assert (beyond.members, beyond.total) == ((), 2)

    @staticmethod
    def test_member_queries_observe_committed_roles_and_release_session_before_role_resolution(
        sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_tenant("workspace"))
            session.add(make_account("member", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1)))
            session.add(TenantAccountJoin(tenant_id="workspace", account_id="member", role=TenantAccountRole.NORMAL))

        checked_out: set[int] = set()

        def checkout(connection: object, _record: object, _proxy: object) -> None:
            checked_out.add(id(connection))

        def checkin(connection: object, _record: object) -> None:
            checked_out.discard(id(connection))

        class RoleResolver:
            def resolve_many(
                self,
                workspace_id: str,
                actor_account_id: str,
                subjects: Sequence[WorkspaceMemberRoleSubject],
                *,
                language: str | None = None,
            ) -> Mapping[str, Sequence[WorkspaceMemberRole]]:
                assert not checked_out
                assert language is None
                assert (workspace_id, actor_account_id) == ("workspace", "actor")
                assert subjects == (WorkspaceMemberRoleSubject("member", "editor"),)
                return {"member": (WorkspaceMemberRole("editor", "Editor"),)}

        event.listen(sqlite_engine, "checkout", checkout)
        event.listen(sqlite_engine, "checkin", checkin)
        try:
            repository = WorkspaceRepository(sqlite_session_factory)
            repository.update_member_role(
                workspace_id="workspace", account_id="member", role=TenantAccountRole.EDITOR, actor_account_id="owner"
            )
            service = WorkspaceMemberQueryService(members=repository, roles=RoleResolver())
            result = service.list_current(RequestContext("request", None, "actor", "workspace"))
            assert result[0].role == "editor"
            assert result[0].roles == (WorkspaceMemberRole("editor", "Editor"),)
            assert not checked_out
        finally:
            event.remove(sqlite_engine, "checkout", checkout)
            event.remove(sqlite_engine, "checkin", checkin)

    @staticmethod
    def test_get_legacy_role_is_scoped_to_workspace_and_account(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        created_at = datetime(2026, 1, 1)
        account = make_account("member", status=AccountStatus.ACTIVE, created_at=created_at)
        workspace = make_tenant("workspace-1")
        other_workspace = make_tenant("workspace-2")
        with sqlite_session_factory.begin() as session:
            session.add_all(
                [
                    account,
                    workspace,
                    other_workspace,
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=account.id,
                        role=TenantAccountRole.DATASET_OPERATOR,
                    ),
                ]
            )

        repository = WorkspaceRepository(sqlite_session_factory)

        assert (
            repository.get_legacy_role(workspace_id=workspace.id, account_id=account.id)
            == TenantAccountRole.DATASET_OPERATOR.value
        )
        assert repository.get_legacy_role(workspace_id=other_workspace.id, account_id=account.id) is None
        assert repository.get_legacy_role(workspace_id=workspace.id, account_id="other-account") is None


class TestWorkspaceRepositoryCases:
    @staticmethod
    def _memberships(sqlite_session_factory: sessionmaker[Session], status: AccountStatus) -> WorkspaceRepository:
        """Workspaces w-old, w-tie-a, w-tie-b (same creation time), an archived one and another account's one."""
        now = datetime(2026, 1, 1)
        with sqlite_session_factory.begin() as session:
            session.add_all(
                [
                    make_account("member", status=status, created_at=now),
                    make_account("other", status=AccountStatus.ACTIVE, created_at=now),
                ]
            )
            for tenant_id, created, tenant_status in (
                ("w-tie-b", now, TenantStatus.NORMAL),
                ("w-old", now - timedelta(days=1), TenantStatus.NORMAL),
                ("w-tie-a", now, TenantStatus.NORMAL),
                ("w-archived", now - timedelta(days=2), TenantStatus.ARCHIVE),
                ("w-other", now - timedelta(days=3), TenantStatus.NORMAL),
            ):
                tenant = make_tenant(tenant_id)
                tenant.created_at, tenant.status = created, tenant_status
                session.add(tenant)
            session.add_all(
                [
                    TenantAccountJoin(tenant_id=tenant_id, account_id="member", role=role)
                    for tenant_id, role in (
                        ("w-tie-b", TenantAccountRole.NORMAL),
                        ("w-old", TenantAccountRole.EDITOR),
                        ("w-tie-a", TenantAccountRole.OWNER),
                        ("w-archived", TenantAccountRole.OWNER),
                    )
                ]
                + [TenantAccountJoin(tenant_id="w-other", account_id="other", role=TenantAccountRole.OWNER)]
            )
        return WorkspaceRepository(sqlite_session_factory)

    @staticmethod
    @pytest.mark.parametrize(
        ("status", "expected_role"),
        [(AccountStatus.ACTIVE, TenantAccountRole.EDITOR), (AccountStatus.BANNED, None)],
    )
    def test_active_member_role_requires_active_account_and_open_workspace_membership(
        sqlite_session_factory: sessionmaker[Session], status: AccountStatus, expected_role: TenantAccountRole | None
    ) -> None:
        repository = TestWorkspaceRepositoryCases._memberships(sqlite_session_factory, status)

        assert repository.active_member_role("w-old", "member") == expected_role
        assert repository.active_member_role("w-archived", "member") is None
        assert repository.active_member_role("w-other", "member") is None

    @staticmethod
    def test_member_workspace_ids_are_the_admitted_workspaces_oldest_first(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        repository = TestWorkspaceRepositoryCases._memberships(sqlite_session_factory, AccountStatus.ACTIVE)

        assert repository.member_workspace_ids("member") == ["w-old", "w-tie-a", "w-tie-b"]
        assert repository.member_workspace_ids("nobody") == []
        assert repository.get_active_account_role(account_id="member", tenant_id="w-old") == TenantAccountRole.EDITOR
        assert repository.get_active_account_role(account_id="member", tenant_id="w-archived") is None
        assert repository.get_active_account_role(account_id="member", tenant_id="w-other") is None

    @staticmethod
    @pytest.mark.parametrize("status", [AccountStatus.BANNED, AccountStatus.CLOSED, AccountStatus.PENDING])
    def test_member_workspace_ids_are_empty_for_an_account_the_membership_check_refuses(
        sqlite_session_factory: sessionmaker[Session], status: AccountStatus
    ) -> None:
        repository = TestWorkspaceRepositoryCases._memberships(sqlite_session_factory, status)

        assert repository.member_workspace_ids("member") == []
        assert repository.get_active_account_role(account_id="member", tenant_id="w-old") is None

    @staticmethod
    @pytest.fixture
    def seeded(sqlite_session_factory: sessionmaker[Session]) -> WorkspaceRepository:
        with sqlite_session_factory() as session:
            now = datetime(2026, 1, 1)
            account = Account(name="Member", email="member@example.com")
            account.id = "a1"
            first = Tenant(name="First", status=TenantStatus.NORMAL)
            first.id, first.created_at = ("w1", now - timedelta(days=1))
            second = Tenant(name="Second", status=TenantStatus.NORMAL)
            second.id, second.created_at = ("w2", now)
            archived = Tenant(name="Archived", status=TenantStatus.ARCHIVE)
            archived.id, archived.created_at = ("w3", now)
            session.add_all(
                [
                    account,
                    first,
                    second,
                    archived,
                    TenantAccountJoin(tenant_id="w1", account_id="a1", role=TenantAccountRole.NORMAL, current=True),
                    TenantAccountJoin(tenant_id="w2", account_id="a1", role=TenantAccountRole.EDITOR),
                    TenantAccountJoin(tenant_id="w3", account_id="a1", role=TenantAccountRole.NORMAL),
                    TenantAccountJoin(tenant_id="w2", account_id="other", role=TenantAccountRole.OWNER),
                ]
            )
            session.commit()
        return WorkspaceRepository(sqlite_session_factory)

    @staticmethod
    def test_creating_workspace_for_existing_account_does_not_provision_contact_identity(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_account("owner", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1)))

        repository = WorkspaceRepository(sqlite_session_factory)
        prepare = partial(WorkspaceCreation, "workspace", "Workspace", "public-key", 0, {})
        created = repository.provision(prepare, owner_id="owner", before_commit=lambda: None)

        assert created is not None
        assert repository.owner_id(created.id) == "owner"
        with sqlite_session_factory() as session:
            assert session.scalar(select(HumanInputContactIdentity.id)) is None

    @staticmethod
    def test_active_owner_id_requires_a_normal_workspace_and_owner_role(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            active = make_tenant("active")
            archived = make_tenant("archived")
            archived.status = TenantStatus.ARCHIVE
            session.add_all(
                [
                    active,
                    archived,
                    make_account("active-owner", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1)),
                    make_account("archived-owner", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1)),
                    TenantAccountJoin(
                        tenant_id=active.id,
                        account_id="active-owner",
                        role=TenantAccountRole.OWNER,
                    ),
                    TenantAccountJoin(
                        tenant_id=archived.id,
                        account_id="archived-owner",
                        role=TenantAccountRole.OWNER,
                    ),
                ]
            )
        repository = WorkspaceRepository(sqlite_session_factory)
        assert repository.active_owner_id(active.id) == "active-owner"
        assert repository.active_owner_id(archived.id) is None
        assert repository.active_owner_id("missing") is None

    @staticmethod
    def test_upsert_member_rejects_a_second_workspace_owner(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Reject a second owner in one tenant and roll back the candidate membership."""
        with sqlite_session_factory.begin() as session:
            workspace = make_tenant("owner-guard-workspace")
            owner = make_account("owner", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1))
            candidate = make_account("candidate", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1))
            session.add_all(
                [
                    workspace,
                    owner,
                    candidate,
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=owner.id,
                        role=TenantAccountRole.OWNER,
                    ),
                ]
            )

        repository = WorkspaceRepository(sqlite_session_factory)
        with pytest.raises(WorkspaceAlreadyHasOwnerError, match="Tenant already has an owner"):
            repository.upsert_member(
                workspace_id=workspace.id,
                account_id=candidate.id,
                role=TenantAccountRole.OWNER,
                actor_account_id=owner.id,
            )

        with sqlite_session_factory() as session:
            assert (
                session.scalar(
                    select(TenantAccountJoin).where(
                        TenantAccountJoin.tenant_id == workspace.id,
                        TenantAccountJoin.account_id == candidate.id,
                    )
                )
                is None
            )

    @staticmethod
    def test_upsert_member_activates_uninitialized_account_atomically(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Joining an uninitialized account activates it in the same commit."""
        with sqlite_session_factory.begin() as session:
            workspace = make_tenant("invite-workspace")
            owner = make_account("owner", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1))
            uninitialized = make_account(
                "uninitialized", status=AccountStatus.UNINITIALIZED, created_at=datetime(2026, 1, 1)
            )
            session.add_all(
                [
                    workspace,
                    owner,
                    uninitialized,
                    TenantAccountJoin(tenant_id=workspace.id, account_id=owner.id, role=TenantAccountRole.OWNER),
                ]
            )

        repository = WorkspaceRepository(sqlite_session_factory)
        result = repository.upsert_member(
            workspace_id=workspace.id,
            account_id=uninitialized.id,
            role=TenantAccountRole.NORMAL,
            actor_account_id=owner.id,
        )

        assert result.created is True
        assert result.account_status == AccountStatus.ACTIVE.value
        with sqlite_session_factory() as session:
            persisted = session.get(Account, uninitialized.id)
            assert persisted is not None
            assert persisted.status == AccountStatus.ACTIVE
            assert persisted.initialized_at is not None

    @staticmethod
    @pytest.mark.parametrize("status", [AccountStatus.PENDING, AccountStatus.BANNED, AccountStatus.CLOSED])
    def test_upsert_member_preserves_non_uninitialized_account_statuses(
        sqlite_session_factory: sessionmaker[Session],
        status: AccountStatus,
    ) -> None:
        """Upserting membership leaves pending, banned, and closed lifecycles untouched."""
        with sqlite_session_factory.begin() as session:
            workspace = make_tenant(f"status-{status.value}")
            owner = make_account("owner", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1))
            candidate = make_account(f"candidate-{status.value}", status=status, created_at=datetime(2026, 1, 1))
            session.add_all(
                [
                    workspace,
                    owner,
                    candidate,
                    TenantAccountJoin(tenant_id=workspace.id, account_id=owner.id, role=TenantAccountRole.OWNER),
                ]
            )

        repository = WorkspaceRepository(sqlite_session_factory)
        result = repository.upsert_member(
            workspace_id=workspace.id,
            account_id=candidate.id,
            role=TenantAccountRole.NORMAL,
            actor_account_id=owner.id,
        )

        assert result.account_status == status.value
        with sqlite_session_factory() as session:
            persisted = session.get(Account, candidate.id)
            assert persisted is not None
            assert persisted.status == status
            assert persisted.initialized_at is None

    @staticmethod
    def test_upsert_member_rolls_back_uninitialized_activation_on_owner_conflict(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """An owner conflict must leave an uninitialized candidate account untouched."""
        with sqlite_session_factory.begin() as session:
            workspace = make_tenant("owner-conflict-uninitialized")
            owner = make_account("owner", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1))
            candidate = make_account("candidate", status=AccountStatus.UNINITIALIZED, created_at=datetime(2026, 1, 1))
            session.add_all(
                [
                    workspace,
                    owner,
                    candidate,
                    TenantAccountJoin(tenant_id=workspace.id, account_id=owner.id, role=TenantAccountRole.OWNER),
                ]
            )

        repository = WorkspaceRepository(sqlite_session_factory)
        with pytest.raises(WorkspaceAlreadyHasOwnerError, match="Tenant already has an owner"):
            repository.upsert_member(
                workspace_id=workspace.id,
                account_id=candidate.id,
                role=TenantAccountRole.OWNER,
                actor_account_id=owner.id,
            )

        with sqlite_session_factory() as session:
            persisted = session.get(Account, candidate.id)
            assert persisted is not None
            assert persisted.status == AccountStatus.UNINITIALIZED
            assert persisted.initialized_at is None
            assert (
                session.scalar(
                    select(TenantAccountJoin).where(
                        TenantAccountJoin.tenant_id == workspace.id,
                        TenantAccountJoin.account_id == candidate.id,
                    )
                )
                is None
            )

    @staticmethod
    def test_provision_only_if_no_active_workspace_activates_uninitialized_existing_member(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Short-circuiting provisioning still heals an uninitialized member without creating a workspace."""
        with sqlite_session_factory.begin() as session:
            session.add_all(
                [
                    make_account("owner", status=AccountStatus.UNINITIALIZED, created_at=datetime(2026, 1, 1)),
                    make_tenant("invited"),
                    TenantAccountJoin(tenant_id="invited", account_id="owner", role=TenantAccountRole.NORMAL),
                ]
            )

        def prepare() -> WorkspaceCreation:
            pytest.fail("Existing active membership must skip workspace preparation.")

        repository = WorkspaceRepository(sqlite_session_factory)
        created = repository.provision(
            prepare,
            owner_id="owner",
            only_if_no_active_workspace=True,
            before_commit=lambda: None,
        )

        assert created is None
        assert repository.list_ids_for_account("owner") == ("invited",)
        with sqlite_session_factory() as session:
            persisted = session.get(Account, "owner")
            assert persisted is not None
            assert persisted.status == AccountStatus.ACTIVE
            assert persisted.initialized_at is not None
            assert persisted.first_workspace_created_at is None

    @staticmethod
    def test_remove_member_enforces_workspace_operator_and_owner_invariants(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """Fail closed within each tenant when workspace, operator, privilege, or owner invariants are missing."""
        created_at = datetime(2026, 1, 1)
        with sqlite_session_factory.begin() as session:
            workspace = make_tenant("removal-guard-workspace")
            accounts = {
                account_id: make_account(account_id, status=AccountStatus.ACTIVE, created_at=created_at)
                for account_id in ("owner", "member", "outsider", "normal-operator")
            }
            session.add_all([workspace, *accounts.values()])
            session.add_all(
                [
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=accounts["owner"].id,
                        role=TenantAccountRole.OWNER,
                    ),
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=accounts["member"].id,
                        role=TenantAccountRole.NORMAL,
                    ),
                    TenantAccountJoin(
                        tenant_id=workspace.id,
                        account_id=accounts["normal-operator"].id,
                        role=TenantAccountRole.NORMAL,
                    ),
                ]
            )

        with pytest.raises(WorkspaceNotFoundError), sqlite_session_factory.begin() as session:
            WorkspaceMemberRemovalRepository(session).remove_member(
                workspace_id="missing-workspace",
                account_id=accounts["member"].id,
                actor_account_id=accounts["owner"].id,
                require_privileged_operator=True,
            )
        with (
            pytest.raises(NoPermissionError, match="no longer a workspace member"),
            sqlite_session_factory.begin() as session,
        ):
            WorkspaceMemberRemovalRepository(session).remove_member(
                workspace_id=workspace.id,
                account_id=accounts["member"].id,
                actor_account_id=accounts["outsider"].id,
                require_privileged_operator=True,
            )
        with (
            pytest.raises(NoPermissionError, match="no longer has permission"),
            sqlite_session_factory.begin() as session,
        ):
            WorkspaceMemberRemovalRepository(session).remove_member(
                workspace_id=workspace.id,
                account_id=accounts["member"].id,
                actor_account_id=accounts["normal-operator"].id,
                require_privileged_operator=True,
            )
        with (
            pytest.raises(NoPermissionError, match="owner cannot be removed"),
            sqlite_session_factory.begin() as session,
        ):
            WorkspaceMemberRemovalRepository(session).remove_member(
                workspace_id=workspace.id,
                account_id=accounts["owner"].id,
                actor_account_id=accounts["owner"].id,
                require_privileged_operator=False,
            )

        with sqlite_session_factory() as session:
            memberships = {
                membership.account_id: membership.role
                for membership in session.scalars(
                    select(TenantAccountJoin).where(TenantAccountJoin.tenant_id == workspace.id)
                )
            }
        assert memberships[accounts["owner"].id] == TenantAccountRole.OWNER
        assert memberships[accounts["member"].id] == TenantAccountRole.NORMAL

    @staticmethod
    def test_provision_rolls_back_a_known_precommit_failure(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        repository = WorkspaceRepository(sqlite_session_factory)

        def reject_before_commit() -> None:
            raise RuntimeError("quota lease lost")

        with pytest.raises(RuntimeError, match="quota lease lost"):
            repository.provision(
                lambda: WorkspaceCreation(
                    id="rolled-back-workspace",
                    name="Rolled Back",
                    encrypt_public_key="public-key",
                    plugin_upgrade_time=0,
                    plugin_upgrade_settings={},
                ),
                owner_id=None,
                before_commit=reject_before_commit,
            )

        with sqlite_session_factory() as session:
            assert session.get(Tenant, "rolled-back-workspace") is None

    @staticmethod
    def test_provision_classifies_after_commit_failure_as_unknown(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        repository = WorkspaceRepository(sqlite_session_factory)

        def fail_after_commit(_session: Session) -> None:
            raise RuntimeError("commit acknowledgement lost")

        event.listen(sqlite_session_factory, "after_commit", fail_after_commit)
        try:
            with pytest.raises(PersistenceCommitOutcomeUnknownError) as raised:
                repository.provision(
                    lambda: WorkspaceCreation(
                        id="committed-workspace",
                        name="Committed",
                        encrypt_public_key="public-key",
                        plugin_upgrade_time=0,
                        plugin_upgrade_settings={},
                    ),
                    owner_id=None,
                    before_commit=lambda: None,
                )
        finally:
            event.remove(sqlite_session_factory, "after_commit", fail_after_commit)

        assert isinstance(raised.value.__cause__, RuntimeError)
        with sqlite_session_factory() as session:
            assert session.get(Tenant, "committed-workspace") is not None

    @staticmethod
    def test_first_workspace_after_joining_keeps_the_invited_workspace_current(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add_all(
                [
                    make_account("owner", status=AccountStatus.ACTIVE, created_at=datetime(2026, 1, 1)),
                    make_tenant("invited"),
                    TenantAccountJoin(
                        tenant_id="invited", account_id="owner", role=TenantAccountRole.NORMAL, current=True
                    ),
                ]
            )
        repository = WorkspaceRepository(sqlite_session_factory)
        assert repository.get_activation("owner") == WorkspaceActivation("invited", None)
        prepare = partial(WorkspaceCreation, "first", "My Workspace", "public-key", 0, {})

        created = repository.provision(
            prepare, owner_id="owner", before_commit=lambda: None, first_workspace_after_joining="invited"
        )

        assert created is not None
        assert created.id == "first"
        assert repository.get_activation("owner") == WorkspaceActivation("invited", created.created_at)
        assert repository.get_account_role(account_id="owner", tenant_id="first") == "owner"
        assert (
            repository.provision(
                prepare, owner_id="owner", before_commit=lambda: None, first_workspace_after_joining="invited"
            )
            is None
        )

    @staticmethod
    @pytest.mark.parametrize(
        ("status", "active_workspaces", "invited_workspace"),
        [
            (AccountStatus.UNINITIALIZED, ("invited",), "invited"),
            (AccountStatus.ACTIVE, (), "invited"),
            (AccountStatus.ACTIVE, ("unrelated",), "invited"),
            (AccountStatus.ACTIVE, ("invited", "another"), "invited"),
            (AccountStatus.ACTIVE, ("invited",), None),
        ],
    )
    def test_first_workspace_ineligible_owner_never_prepares_workspace(
        sqlite_session_factory: sessionmaker[Session],
        status: AccountStatus,
        active_workspaces: tuple[str, ...],
        invited_workspace: str | None,
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_account("owner", status=status, created_at=datetime(2026, 1, 1)))
            for workspace_id in active_workspaces:
                session.add(make_tenant(workspace_id))
                session.add(
                    TenantAccountJoin(tenant_id=workspace_id, account_id="owner", role=TenantAccountRole.NORMAL)
                )

        def prepare() -> WorkspaceCreation:
            pytest.fail("Ineligible owners must be rejected before workspace preparation.")

        repository = WorkspaceRepository(sqlite_session_factory)
        assert (
            repository.provision(
                prepare,
                owner_id="owner",
                only_if_no_active_workspace=invited_workspace is None,
                first_workspace_after_joining=invited_workspace,
                before_commit=lambda: None,
            )
            is None
        )
        assert set(repository.list_ids_for_account("owner")) == set(active_workspaces)
        assert repository.get_activation("owner").first_workspace_created_at is None

    @staticmethod
    def test_activation_reports_a_missing_owner(seeded: WorkspaceRepository) -> None:
        with pytest.raises(WorkspaceOwnerNotFoundError):
            seeded.get_activation("absent")

    @staticmethod
    def test_names_by_ids_returns_only_existing_requested_workspaces(seeded: WorkspaceRepository) -> None:
        assert seeded.names_by_ids(["w1", "w3", "missing", "w1"]) == {"w1": "First", "w3": "Archived"}
        assert seeded.names_by_ids(["missing"]) == {}

    @staticmethod
    def test_names_by_ids_short_circuits_empty_input(unbound_session_factory: sessionmaker[Session]) -> None:
        repository = WorkspaceRepository(unbound_session_factory)
        assert repository.names_by_ids([]) == {}

    @staticmethod
    def test_lists_preserve_visibility_order_and_archived_memberships(seeded: WorkspaceRepository) -> None:
        assert [row.id for row in seeded.list_for_account("a1")] == ["w1", "w2"]
        assert seeded.list_for_account("absent") == ()
        assert set(seeded.list_ids_for_account("a1")) == {"w1", "w2", "w3"}
        assert {row.id for row in seeded.list_account_access_workspaces("a1")} == {"w1", "w2", "w3"}
        assert [(row.id, row.name, row.role, row.current) for row in seeded.list_for_device_flow("a1")] == [
            ("w1", "First", "normal", True),
            ("w2", "Second", "editor", False),
            ("w3", "Archived", "normal", False),
        ]
        assert seeded.get_many(()) == ()
        assert seeded.has_active_membership("a1")
        assert not seeded.has_active_for_account("absent")
        page = seeded.list_all(page=1, limit=2)
        assert page.total == 3
        assert page.has_more
        assert seeded.list_all(page=3, limit=2).data == ()

    @staticmethod
    def test_snapshot_role_is_scoped_to_both_account_and_workspace(seeded: WorkspaceRepository) -> None:
        snapshot = seeded.get_for_account("w2", "a1")
        assert snapshot is not None
        assert snapshot.role == "editor"
        assert snapshot.has_privileged_member
        with pytest.raises(WorkspaceNotFoundError):
            seeded.get_for_account("w1", "other")
        assert seeded.get_for_account("missing", "a1") is None

    @staticmethod
    def test_membership_role_is_scoped_to_both_account_and_workspace(seeded: WorkspaceRepository) -> None:
        assert seeded.get_account_role(tenant_id="w1", account_id="a1") == "normal"
        assert seeded.get_account_role(tenant_id="w2", account_id="a1") == "editor"
        assert seeded.get_account_role(tenant_id="w2", account_id="other") == "owner"
        assert seeded.get_account_role(tenant_id="w1", account_id="other") is None
        assert seeded.get_account_role(tenant_id="w2", account_id="missing") is None

    @staticmethod
    def test_switch_updates_only_the_requesting_account(
        seeded: WorkspaceRepository, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        seeded.switch(account_id="a1", workspace_id="w2")
        with sqlite_session_factory() as session:
            memberships = session.scalars(select(TenantAccountJoin).where(TenantAccountJoin.account_id == "a1")).all()
            assert [row.tenant_id for row in memberships if row.current] == ["w2"]
            assert next(row for row in memberships if row.tenant_id == "w2").last_opened_at is not None
            other = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == "other"))
            assert other is not None
            assert not other.current

    @staticmethod
    @pytest.mark.parametrize("workspace", ["w3", "missing"])
    def test_switch_rejects_archived_and_unlinked_without_changing_current(
        seeded: WorkspaceRepository, sqlite_session_factory: sessionmaker[Session], workspace: str
    ) -> None:
        with pytest.raises(WorkspaceNotLinkedError):
            seeded.switch(account_id="a1", workspace_id=workspace)
        with sqlite_session_factory() as session:
            current = session.scalar(
                select(TenantAccountJoin.tenant_id).where(
                    TenantAccountJoin.account_id == "a1", TenantAccountJoin.current.is_(True)
                )
            )
            assert current == "w1"

    @staticmethod
    def test_writes_commit_and_other_accounts_cannot_mutate(
        seeded: WorkspaceRepository, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(make_upload_file(file_id="logo", tenant_id="w1"))

        assert seeded.rename(workspace_id="w1", account_id="a1", name="New").name == "New"
        config = WorkspaceCustomConfig(False, "logo")
        seeded.update_custom_config(workspace_id="w1", account_id="a1", changes=config)
        with pytest.raises(WorkspaceNotFoundError):
            seeded.rename(workspace_id="w1", account_id="other", name="Unauthorized")
        with sqlite_session_factory() as session:
            tenant = session.get(Tenant, "w1")
            assert tenant is not None
            assert tenant.name == "New"
            assert tenant.custom_config_dict == {"remove_webapp_brand": False, "replace_webapp_logo": "logo"}

    @staticmethod
    def test_write_rolls_back_on_commit_failure(
        seeded: WorkspaceRepository, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        def fail_flush(_session: Session, _flush_context: object, _instances: object) -> None:
            raise RuntimeError("write failed")

        event.listen(sqlite_session_factory, "before_flush", fail_flush)
        try:
            with pytest.raises(RuntimeError, match="write failed"):
                seeded.rename(workspace_id="w1", account_id="a1", name="Failed")
        finally:
            event.remove(sqlite_session_factory, "before_flush", fail_flush)
        snapshot = seeded.get_for_account("w1", "a1")
        assert snapshot is not None
        assert snapshot.name == "First"

    @staticmethod
    def test_sessions_are_closed_before_feature_and_plan_io(
        seeded: WorkspaceRepository, sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine
    ) -> None:
        checked_out = set()

        def checkout(connection: object, _record: object, _proxy: object) -> None:
            checked_out.add(id(connection))

        def checkin(connection: object, _record: object) -> None:
            checked_out.discard(id(connection))

        event.listen(sqlite_engine, "checkout", checkout)
        event.listen(sqlite_engine, "checkin", checkin)
        features = create_autospec(WorkspaceFeatureGateway, instance=True)

        def get_features(workspace_id: str) -> WorkspaceFeatures:
            assert not checked_out
            with sqlite_session_factory() as session:
                tenant = session.get(Tenant, workspace_id)
                assert tenant is not None
                assert tenant.name == "Committed"
            return WorkspaceFeatures(False, EffectiveCreditPool())

        features.get_features.side_effect = get_features
        service = WorkspaceService(
            workspaces=seeded, features=features, logos=create_autospec(WorkspaceLogoGateway, instance=True)
        )
        context = RequestContext("request", None, "a1", "w1")
        try:
            service.rename(context, "Committed")
            plans = Mock()

            def resolve_many(_ids: Sequence[str]) -> dict[str, str]:
                assert not checked_out
                return {"w1": "team"}

            plans.resolve_many.side_effect = resolve_many
            result = WorkspaceQueryService(workspaces=seeded, plans=plans).list_for_account(context)
            assert result[0].current
            assert result[0].plan == "team"
            assert result[1].plan == "sandbox"
            assert not checked_out
        finally:
            event.remove(sqlite_engine, "checkout", checkout)
            event.remove(sqlite_engine, "checkin", checkin)


class TestWorkspaceInnerRepositoryMethods:
    @staticmethod
    def test_inner_workspace_queries_and_commands_cover_filters_cas_and_knowledge_fs(
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        now = datetime(2026, 6, 1, 12, 0, 0)
        owner = make_account("owner-1", status=AccountStatus.ACTIVE, created_at=now)
        member = make_account("member-1", status=AccountStatus.ACTIVE, created_at=now)
        extra = make_account("member-2", status=AccountStatus.ACTIVE, created_at=now)
        ws1 = make_tenant("ws-inner-1")
        ws1.name = "Alpha Team"
        ws1.encrypt_public_key = "pub-pem"
        ws2 = make_tenant("ws-inner-2")
        ws2.name = "Beta Team"
        ws2.status = TenantStatus.ARCHIVE
        space = KnowledgeFSControlSpace(
            tenant_id=ws1.id,
            owner_account_id=owner.id,
            provisioning_key="inner-test-space",
            knowledge_space_id="20000000-0000-4000-8000-000000000001",
            state=KnowledgeFSControlSpaceState.ACTIVE,
        )
        with sqlite_session_factory.begin() as session:
            session.add_all([owner, member, extra, ws1, ws2, space])
            session.flush()
            session.add(
                KnowledgeFSAuthorizationRevision(
                    tenant_id=ws1.id,
                    control_space_id=space.id,
                    membership_epoch=1,
                    space_acl_epoch=1,
                )
            )
            session.add(
                TenantAccountJoin(tenant_id=ws1.id, account_id=owner.id, role=TenantAccountRole.OWNER, current=True)
            )

        repo = WorkspaceRepository(sqlite_session_factory)

        # Workspace queries
        assert repo.get_workspace("missing") is None
        got = repo.get_workspace(ws1.id)
        assert got is not None
        assert got.encrypt_public_key == "pub-pem"
        assert {w.id for w in repo.batch_get_workspaces((ws1.id, ws2.id))} == {ws1.id, ws2.id}

        page = repo.search_workspaces(
            InnerWorkspaceSearchParams(
                id_in=(ws1.id, ws2.id),
                name="Alpha Team",
                name_ieq="alpha team",
                name_icontains="alpha",
                status=TenantStatus.NORMAL.value,
                created_at_gte=datetime(2020, 1, 1),
                include_count=True,
            )
        )
        assert page.total == 1
        assert page.items[0].id == ws1.id

        # Workspace update & not-found
        updated_ws = repo.update_workspace(ws2.id, InnerWorkspaceUpdateInput(name="Beta Renamed", status="normal"))
        assert updated_ws.name == "Beta Renamed"
        assert updated_ws.status == "normal"
        with pytest.raises(InnerWorkspaceNotFoundError):
            repo.update_workspace("missing", InnerWorkspaceUpdateInput(name="X"))
        with pytest.raises(InnerWorkspaceNotFoundError):
            repo.delete_workspace("missing")

        # Member add (idempotent + current flag upgrade) & search
        join1 = repo.add_member(
            InnerWorkspaceMemberAddInput(
                workspace_id=ws1.id, account_id=member.id, role="normal", current=False, invited_by=owner.id
            )
        )
        join1_again = repo.add_member(
            InnerWorkspaceMemberAddInput(workspace_id=ws1.id, account_id=member.id, role="normal", current=True)
        )
        assert join1_again.id == join1.id
        assert join1_again.current is True
        join2 = repo.add_member(
            InnerWorkspaceMemberAddInput(workspace_id=ws1.id, account_id=extra.id, role="editor", current=False)
        )

        members_page = repo.search_members(
            InnerWorkspaceMemberSearchParams(
                workspace_id_in=(ws1.id,),
                account_id_in=(member.id,),
                role="normal",
                invited_by=owner.id,
                current=True,
                include_count=True,
            )
        )
        assert members_page.total == 1
        assert members_page.items[0].id == join1.id

        # Member update (CAS guard, role change, not-found)
        with pytest.raises(InnerWorkspaceMemberNotFoundError):
            repo.update_member("missing", InnerWorkspaceMemberUpdateInput(role="admin"))
        with pytest.raises(InnerWorkspaceMemberConflictError):
            repo.update_member(join1.id, InnerWorkspaceMemberUpdateInput(role="admin", expected_role="editor"))
        join1_upd = repo.update_member(
            join1.id, InnerWorkspaceMemberUpdateInput(role="admin", current=False, expected_role="normal")
        )
        assert join1_upd.role == "admin"
        assert join1_upd.current is False

        # Ownership transfer (conflict, not-found, success)
        with pytest.raises(InnerWorkspaceMemberConflictError):
            repo.transfer_ownership(
                InnerWorkspaceOwnershipTransferInput(
                    workspace_id=ws1.id, from_account_id=member.id, to_account_id=owner.id
                )
            )
        with pytest.raises(InnerWorkspaceMemberNotFoundError):
            repo.transfer_ownership(
                InnerWorkspaceOwnershipTransferInput(
                    workspace_id=ws1.id, from_account_id=owner.id, to_account_id="not-a-member"
                )
            )
        former, new_owner = repo.transfer_ownership(
            InnerWorkspaceOwnershipTransferInput(
                workspace_id=ws1.id, from_account_id=owner.id, to_account_id=member.id, from_new_role="admin"
            )
        )
        assert former.role == "admin"
        assert new_owner.role == "owner"

        # Single delete + batch delete (including empty match)
        with pytest.raises(InnerWorkspaceMemberNotFoundError):
            repo.delete_member("missing")
        repo.delete_member(join2.id)
        assert (
            repo.batch_delete_members(
                InnerWorkspaceMemberBatchDeleteInput(
                    workspace_id=ws1.id, account_id="nobody", join_ids=("none",), role_neq="owner"
                )
            )
            == 0
        )
        assert (
            repo.batch_delete_members(
                InnerWorkspaceMemberBatchDeleteInput(workspace_id=ws1.id, account_id=owner.id, role_neq="owner")
            )
            == 1
        )

        # KnowledgeFS membership_epoch bumped by inner membership writes
        with sqlite_session_factory() as session:
            rev = session.scalar(
                select(KnowledgeFSAuthorizationRevision).where(KnowledgeFSAuthorizationRevision.tenant_id == ws1.id)
            )
            assert rev is not None
            assert rev.membership_epoch > 1

        # Delete workspace
        repo.delete_workspace(ws2.id)
        assert repo.get_workspace(ws2.id) is None
