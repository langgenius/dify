from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from unittest.mock import MagicMock, call

import pytest
from pytest_mock import MockerFixture
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from enums.account import TenantAccountJoinStatus
from extensions.ext_redis import RedisClientWrapper
from models.account import Account, AccountStatus, TenantAccountJoin, TenantAccountRole
from repositories.account_activation_repository import SQLAlchemyAccountActivationRepository
from repositories.workspace.workspace_repository import WorkspaceMemberRemovalRepository
from services.account.adapters import (
    BillingAccountActivationEligibility,
    BillingWorkspaceMembershipCache,
    DeploymentWorkspaceInvitePolicy,
    RBACWorkspaceMemberAccessSync,
    RedisInvitationTokenStore,
)
from services.account_activation_service import AccountActivationService, ActivationCommitOutcomeUnknownError
from services.account_errors import AccountEmailDomainSuspendedError as EmailDomainSuspendedError
from services.account_errors import (
    FrozenAccountError,
    InvalidInvitationError,
    InvitationAccountMismatchError,
    InvitationWorkspaceFullError,
)
from services.entities.account_activation_entities import (
    AccountInvitation,
    AccountSetup,
    ActivationCommand,
    ActivationPersistenceResult,
    InvitationLookup,
    InvitationToken,
)
from services.errors.workspace import WorkspaceInvitationQuotaError
from tests.helpers.unit.model_factories import make_account, make_tenant


def _lookup(email: str | None = "invitee@example.com") -> InvitationLookup:
    return InvitationLookup(workspace_id="workspace-1", email=email, token="token-1")


def _invitation(
    *,
    account_status: str = "pending",
    role: str | None = None,
    requires_setup: bool | None = None,
    membership_exists: bool = False,
) -> AccountInvitation:
    return AccountInvitation(
        account_id="account-1",
        account_email="invitee@example.com",
        account_status=account_status,
        workspace_id="workspace-1",
        workspace_name="Workspace",
        role=role,
        requires_setup=requires_setup,
        membership_exists=membership_exists,
    )


class _InvitationAdmission:
    def acquire(self, workspace_id: str) -> AbstractContextManager[object]:
        del workspace_id
        return nullcontext(object())

    def check_invitation_quota(self, workspace_id: str) -> None:
        del workspace_id


@pytest.fixture
def service(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    capacity: _Capacity,
) -> AccountActivationService:
    redis, commands = redis_transport
    commands.return_value = b"account-1"

    def execute(command: object, key: object, *_args: object, **_kwargs: object) -> object:
        if command == "GET" and str(key).endswith(":state"):
            return None
        return commands.return_value

    commands.side_effect = execute
    with sqlite_session_factory.begin() as session:
        session.add(make_account(email="invitee@example.com", status=AccountStatus.PENDING))
        session.add(make_tenant(tenant_id="workspace-1", name="Workspace"))
    return AccountActivationService(
        tokens=RedisInvitationTokenStore(redis=redis),
        accounts=SQLAlchemyAccountActivationRepository(sqlite_session_factory),
        workspace_policy=DeploymentWorkspaceInvitePolicy(),
        eligibility=BillingAccountActivationEligibility(enabled=True),
        invitation_admission=_InvitationAdmission(),
        capacity=capacity,
        membership_cache=BillingWorkspaceMembershipCache(enabled=True),
        member_access_sync=RBACWorkspaceMemberAccessSync(enabled=True),
    )


@pytest.fixture
def boundaries(service: AccountActivationService, mocker: MockerFixture) -> dict[str, MagicMock]:
    return {
        "find": mocker.spy(service._tokens, "find"),
        "claim": mocker.patch.object(service._tokens, "claim", return_value="claim-1"),
        "release": mocker.patch.object(service._tokens, "release"),
        "complete_activation": mocker.patch.object(service._tokens, "complete_activation"),
        "complete_membership": mocker.patch.object(service._tokens, "complete_membership"),
        "membership_consumed": mocker.patch.object(service._tokens, "is_membership_consumed", return_value=False),
        "resolve": mocker.spy(service._accounts, "resolve"),
        "activate": mocker.spy(service._accounts, "activate"),
        "quota": mocker.spy(service._invitation_admission, "check_invitation_quota"),
        "capacity": mocker.patch.object(service._eligibility, "has_account_capacity", return_value=True),
        "policy": mocker.patch("services.account.adapters.check_workspace_member_invite_permission"),
        "freeze": mocker.patch("services.account.adapters.BillingService.get_email_freeze_type", return_value=None),
        "cache": mocker.patch("services.account.adapters.BillingService.clean_billing_info_cache"),
        "sync": mocker.patch(
            "tasks.initialize_created_app_rbac_access_task.sync_joined_workspace_member_rbac_access_task.delay"
        ),
    }


class TestCheckInvitation:
    def test_returns_invalid_without_touching_database_when_token_is_missing(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        redis_transport[1].return_value = None

        result = service.check(_lookup())

        assert result.is_valid is False
        assert result.data is None
        boundaries["resolve"].assert_not_called()
        boundaries["policy"].assert_not_called()

    def test_does_not_repeat_database_lookup_for_normalized_email(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.execute(delete(Account))

        result = service.check(_lookup())

        assert result.is_valid is False
        boundaries["resolve"].assert_called_once_with(
            InvitationToken(account_id="account-1", email="invitee@example.com", workspace_id="workspace-1")
        )
        boundaries["policy"].assert_not_called()

    def test_falls_back_to_normalized_email_and_applies_workspace_policy(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
    ) -> None:
        result = service.check(_lookup("Invitee@Example.com"))

        assert result.is_valid is True
        assert result.data is not None
        assert result.data.requires_setup is True
        assert result.data.account_status == "pending"
        assert result.data.is_current_account is False
        assert boundaries["find"].call_args_list == [
            call(_lookup("Invitee@Example.com")),
            call(_lookup("invitee@example.com")),
        ]
        assert boundaries["resolve"].call_args_list == [
            call(InvitationToken(account_id="account-1", email=email, workspace_id="workspace-1"))
            for email in ("Invitee@Example.com", "invitee@example.com")
        ]
        boundaries["policy"].assert_called_once_with("workspace-1")

    @pytest.mark.parametrize(
        ("authenticated_account_id", "expected_match"),
        [
            ("account-1", True),
            ("other-account", False),
            (None, False),
        ],
    )
    def test_reports_whether_authenticated_account_matches_invitation(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        authenticated_account_id: str | None,
        expected_match: bool,
    ) -> None:
        result = service.check(_lookup(), authenticated_account_id=authenticated_account_id)

        assert result.is_valid is True
        assert result.data is not None
        assert result.data.is_current_account is expected_match
        boundaries["policy"].assert_called_once_with("workspace-1")


class TestActivateInvitation:
    def test_rejects_authenticated_account_mismatch_before_side_effects(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
    ) -> None:
        with pytest.raises(InvitationAccountMismatchError):
            service.activate(
                ActivationCommand(invitation=_lookup()),
                authenticated_account_id="different-account",
            )

        boundaries["freeze"].assert_not_called()
        boundaries["claim"].assert_not_called()
        boundaries["activate"].assert_not_called()
        boundaries["sync"].assert_not_called()

    @pytest.mark.parametrize(
        ("freeze_type", "error"),
        [("freeze", FrozenAccountError), ("email_domain_suspended", EmailDomainSuspendedError)],
    )
    def test_rejects_ineligible_account_without_consuming_token(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        freeze_type: str,
        error: type[Exception],
    ) -> None:
        boundaries["freeze"].return_value = freeze_type

        with pytest.raises(error):
            service.activate(ActivationCommand(invitation=_lookup()), authenticated_account_id=None)

        boundaries["freeze"].assert_called_once_with("invitee@example.com")
        boundaries["claim"].assert_not_called()
        boundaries["activate"].assert_not_called()
        boundaries["sync"].assert_not_called()

    def test_requires_all_setup_fields_before_consuming_token(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
    ) -> None:
        with pytest.raises(InvalidInvitationError):
            service.activate(
                ActivationCommand(invitation=_lookup(), name="Name"),
                authenticated_account_id=None,
            )

        boundaries["claim"].assert_not_called()
        boundaries["activate"].assert_not_called()
        boundaries["sync"].assert_not_called()

    @pytest.mark.parametrize("role", [None, "owner"])
    def test_activates_anonymous_invitation_and_invalidates_new_membership_cache(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
        role: str | None,
    ) -> None:
        lookup = _lookup("Invitee@Example.com")
        if role == "owner":
            lookup = InvitationLookup(workspace_id=None, email=None, token="token-1")
            redis_transport[1].return_value = (
                b'{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1",'
                b'"role":"owner","requires_setup":true}'
            )
        command = ActivationCommand(
            invitation=lookup,
            name="John Doe",
            interface_language="en-US",
            timezone="UTC",
        )

        service.activate(command, authenticated_account_id=None)

        boundaries["freeze"].assert_called_once_with("invitee@example.com")
        normalized_lookup = _lookup("invitee@example.com") if role is None else lookup
        boundaries["claim"].assert_called_once_with(normalized_lookup, require_unused_membership=False)
        boundaries["complete_activation"].assert_called_once_with(normalized_lookup, "claim-1")
        boundaries["activate"].assert_called_once_with(
            _invitation(role=role, requires_setup=True if role == "owner" else None),
            role="normal",
            setup=AccountSetup(name="John Doe", interface_language="en-US", timezone="UTC"),
            create_membership=True,
        )
        boundaries["cache"].assert_called_once_with("workspace-1")
        boundaries["sync"].assert_called_once_with("workspace-1", "account-1", operator_account_id=None)
        with sqlite_session_factory() as session:
            account = session.get(Account, "account-1")
            membership = session.scalar(select(TenantAccountJoin))
            assert account is not None
            assert membership is not None
            assert (account.name, account.interface_language, account.timezone) == ("John Doe", "en-US", "UTC")
            assert account.status == AccountStatus.ACTIVE
            assert account.initialized_at is not None
            assert membership.role == TenantAccountRole.NORMAL
            assert membership.current is True

    def test_preserves_existing_membership_cache_and_ignores_setup_fields(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            account = session.get(Account, "account-1")
            assert account is not None
            account.status = AccountStatus.ACTIVE
            session.add(
                TenantAccountJoin(tenant_id="workspace-1", account_id="account-1", role=TenantAccountRole.EDITOR)
            )
        redis_transport[1].return_value = (
            b'{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1",'
            b'"role":"editor","requires_setup":false}'
        )

        service.activate(
            ActivationCommand(
                invitation=InvitationLookup(workspace_id=None, email=None, token="token-1"),
                name="Ignored",
                interface_language="zh-Hans",
                timezone="Asia/Shanghai",
            ),
            authenticated_account_id="account-1",
        )

        boundaries["activate"].assert_called_once_with(
            _invitation(
                account_status="active",
                role="editor",
                requires_setup=False,
                membership_exists=True,
            ),
            role="editor",
            setup=None,
            create_membership=False,
        )
        boundaries["cache"].assert_called_once_with("workspace-1")
        boundaries["quota"].assert_not_called()
        boundaries["sync"].assert_called_once_with("workspace-1", "account-1", operator_account_id=None)
        with sqlite_session_factory() as session:
            account = session.get(Account, "account-1")
            memberships = session.scalars(select(TenantAccountJoin)).all()
            assert account is not None
            assert account.name == "Test User"
            assert len(memberships) == 1
            assert memberships[0].role == TenantAccountRole.EDITOR
            assert memberships[0].current is True

    def test_releases_claim_when_member_quota_rejects_before_persistence(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            account = session.get(Account, "account-1")
            assert account is not None
            account.status = AccountStatus.ACTIVE
        boundaries["quota"].side_effect = WorkspaceInvitationQuotaError()

        with pytest.raises(WorkspaceInvitationQuotaError):
            service.activate(ActivationCommand(invitation=_lookup()), authenticated_account_id="account-1")

        boundaries["release"].assert_called_once_with(_lookup(), "claim-1")
        boundaries["activate"].assert_not_called()
        boundaries["complete_activation"].assert_not_called()

    def test_releases_claim_when_pending_activation_has_no_seat(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
    ) -> None:
        boundaries["capacity"].return_value = False

        with pytest.raises(WorkspaceInvitationQuotaError) as raised:
            service.activate(
                ActivationCommand(
                    invitation=_lookup(),
                    name="John Doe",
                    interface_language="en-US",
                    timezone="UTC",
                ),
                authenticated_account_id=None,
            )

        assert raised.value.seats is True
        boundaries["release"].assert_called_once_with(_lookup(), "claim-1")
        boundaries["activate"].assert_not_called()

    def test_releases_claim_when_activation_transaction_rolls_back(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        mocker: MockerFixture,
    ) -> None:
        mocker.patch.object(service._accounts, "activate", side_effect=RuntimeError("transaction rolled back"))

        with pytest.raises(RuntimeError, match="transaction rolled back"):
            service.activate(
                ActivationCommand(
                    invitation=_lookup(),
                    name="John Doe",
                    interface_language="en-US",
                    timezone="UTC",
                ),
                authenticated_account_id=None,
            )

        boundaries["release"].assert_called_once_with(_lookup(), "claim-1")
        boundaries["complete_activation"].assert_not_called()

    def test_keeps_claim_when_activation_commit_outcome_is_unknown(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        mocker: MockerFixture,
    ) -> None:
        mocker.patch.object(
            service._accounts,
            "activate",
            side_effect=ActivationCommitOutcomeUnknownError("commit outcome unknown"),
        )

        with pytest.raises(ActivationCommitOutcomeUnknownError, match="commit outcome unknown"):
            service.activate(
                ActivationCommand(
                    invitation=_lookup(),
                    name="John Doe",
                    interface_language="en-US",
                    timezone="UTC",
                ),
                authenticated_account_id=None,
            )

        boundaries["release"].assert_not_called()
        boundaries["complete_activation"].assert_not_called()

    def test_releases_claim_and_runs_other_finalizers_when_token_completion_fails_after_commit(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
    ) -> None:
        boundaries["complete_activation"].side_effect = RuntimeError("redis unavailable")

        with pytest.raises(RuntimeError, match="redis unavailable"):
            service.activate(
                ActivationCommand(
                    invitation=_lookup(),
                    name="John Doe",
                    interface_language="en-US",
                    timezone="UTC",
                ),
                authenticated_account_id=None,
            )

        boundaries["release"].assert_called_once_with(_lookup(), "claim-1")
        boundaries["cache"].assert_called_once_with("workspace-1")
        boundaries["sync"].assert_called_once_with("workspace-1", "account-1", operator_account_id=None)

    def test_cache_failure_keeps_token_replayable_and_does_not_skip_access_sync(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        boundaries["cache"].side_effect = RuntimeError("cache unavailable")

        with pytest.raises(RuntimeError, match="cache unavailable"):
            service.activate(
                ActivationCommand(
                    invitation=_lookup(),
                    name="John Doe",
                    interface_language="en-US",
                    timezone="UTC",
                ),
                authenticated_account_id=None,
            )

        boundaries["complete_activation"].assert_not_called()
        boundaries["release"].assert_called_once_with(_lookup(), "claim-1")
        boundaries["sync"].assert_called_once_with("workspace-1", "account-1", operator_account_id=None)

        boundaries["cache"].side_effect = None
        service.activate(ActivationCommand(invitation=_lookup()), authenticated_account_id="account-1")

        boundaries["complete_activation"].assert_called_once_with(_lookup(), "claim-1")
        assert boundaries["activate"].call_args_list[-1].kwargs["create_membership"] is False
        with sqlite_session_factory() as session:
            assert len(session.scalars(select(TenantAccountJoin)).all()) == 1

    def test_unconsumed_invitation_cannot_reopen_a_disabled_membership(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        lookup = _lookup()
        assert service.check(lookup).is_valid
        with sqlite_session_factory.begin() as session:
            session.add(
                TenantAccountJoin(
                    tenant_id="workspace-1",
                    account_id="account-1",
                    role=TenantAccountRole.EDITOR,
                    status=TenantAccountJoinStatus.DISABLED,
                )
            )

        assert not service.check(lookup).is_valid
        with pytest.raises(InvalidInvitationError):
            service.activate(
                ActivationCommand(invitation=lookup, name="Invited", interface_language="en-US", timezone="UTC"),
                authenticated_account_id="account-1",
            )
        _, commands = redis_transport
        commands.return_value = b'{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1"}'
        assert not service.ensure_membership(account_id="account-1", email="invitee@example.com", token="token-1")
        boundaries["claim"].assert_not_called()
        boundaries["activate"].assert_not_called()
        boundaries["sync"].assert_not_called()

    def test_full_workspace_rejects_acceptance_and_keeps_the_link(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        capacity: _Capacity,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        capacity.full = True

        with pytest.raises(InvitationWorkspaceFullError):
            service.activate(
                ActivationCommand(invitation=_lookup(), name="John Doe", interface_language="en-US", timezone="UTC"),
                authenticated_account_id=None,
            )

        assert capacity.locked == ["workspace-1"]
        assert capacity.checked == [("workspace-1", "account-1")]
        boundaries["complete_activation"].assert_not_called()
        boundaries["activate"].assert_not_called()
        boundaries["cache"].assert_not_called()
        with sqlite_session_factory() as session:
            assert session.scalar(select(TenantAccountJoin)) is None
            account = session.get(Account, "account-1")
            assert account is not None
            assert account.status == AccountStatus.PENDING

    def test_failed_write_keeps_the_link_for_a_retry(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        write = SQLAlchemyAccountActivationRepository(sqlite_session_factory).activate
        attempts: list[int] = []

        def fail_first_write(
            invitation: AccountInvitation, *, role: str, setup: AccountSetup | None, create_membership: bool = True
        ) -> ActivationPersistenceResult | None:
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("database unavailable")
            return write(invitation, role=role, setup=setup, create_membership=create_membership)

        boundaries["activate"].side_effect = fail_first_write
        command = ActivationCommand(invitation=_lookup(), name="John Doe", interface_language="en-US", timezone="UTC")

        with pytest.raises(RuntimeError):
            service.activate(command, authenticated_account_id=None)
        boundaries["complete_activation"].assert_not_called()
        with sqlite_session_factory() as session:
            assert session.scalar(select(TenantAccountJoin)) is None

        service.activate(command, authenticated_account_id=None)

        boundaries["complete_activation"].assert_called_once()
        with sqlite_session_factory() as session:
            membership = session.scalar(select(TenantAccountJoin))
            assert membership is not None
            assert membership.current is True

    def test_link_revoked_while_waiting_for_the_lock_grants_nothing(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        capacity: _Capacity,
        redis_transport: tuple[RedisClientWrapper, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        def revoke_by_resend() -> None:
            redis_transport[1].return_value = None

        capacity.while_waiting_for_lock = revoke_by_resend

        with pytest.raises(InvalidInvitationError):
            service.activate(
                ActivationCommand(invitation=_lookup(), name="John Doe", interface_language="en-US", timezone="UTC"),
                authenticated_account_id=None,
            )

        assert capacity.checked == []
        boundaries["complete_activation"].assert_not_called()
        boundaries["activate"].assert_not_called()
        with sqlite_session_factory() as session:
            assert session.scalar(select(TenantAccountJoin)) is None


class TestEnsureMembership:
    def test_another_old_invitation_cannot_restore_membership_after_activation_and_removal(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        """An older invitation must leave an activated account's removed membership absent."""
        revoked = False
        older_payload = (
            b'{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1",'
            b'"role":"editor","requires_setup":true}'
        )

        def redis_command(command: object, key: object, *_args: object, **_kwargs: object) -> object:
            if command != "GET":
                return 1
            if str(key).endswith(":state"):
                return b"revoked" if revoked else None
            if str(key) == "member_invite:token:token-b":
                return older_payload
            return b"account-1"

        def complete_activation(invitation: InvitationLookup, claim_id: str) -> None:
            nonlocal revoked
            assert invitation == _lookup()
            assert claim_id == "claim-1"
            revoked = True

        redis_transport[1].side_effect = redis_command
        boundaries["complete_activation"].side_effect = complete_activation
        with sqlite_session_factory.begin() as session:
            owner = make_account(account_id="owner-1", email="owner@example.com")
            session.add_all(
                [
                    owner,
                    TenantAccountJoin(
                        tenant_id="workspace-1",
                        account_id=owner.id,
                        role=TenantAccountRole.OWNER,
                    ),
                ]
            )

        service.activate(
            ActivationCommand(
                invitation=_lookup(),
                name="Invitee",
                interface_language="en-US",
                timezone="UTC",
            ),
            authenticated_account_id=None,
        )
        with sqlite_session_factory.begin() as session:
            WorkspaceMemberRemovalRepository(session).remove_member(
                workspace_id="workspace-1",
                account_id="account-1",
                actor_account_id="owner-1",
                require_privileged_operator=True,
            )

        assert (
            service.ensure_membership(
                account_id="account-1",
                email="invitee@example.com",
                token="token-b",
            )
            is False
        )
        with sqlite_session_factory() as session:
            assert (
                session.scalar(
                    select(TenantAccountJoin).where(
                        TenantAccountJoin.tenant_id == "workspace-1",
                        TenantAccountJoin.account_id == "account-1",
                    )
                )
                is None
            )

    def test_missing_token_returns_false_without_revoking(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        redis_transport[1].return_value = None

        assert service.ensure_membership(account_id="account-1", email="invitee@example.com", token="missing") is False

        boundaries["claim"].assert_not_called()
        boundaries["activate"].assert_not_called()
        boundaries["cache"].assert_not_called()
        boundaries["sync"].assert_not_called()

    @pytest.mark.parametrize(
        ("role", "stored_role"),
        [
            ("editor", TenantAccountRole.EDITOR),
            (None, TenantAccountRole.NORMAL),
            ("owner", TenantAccountRole.NORMAL),
        ],
    )
    def test_restores_membership_once_and_preserves_activation(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
        role: str | None,
        stored_role: TenantAccountRole,
    ) -> None:
        with sqlite_session_factory.begin() as session:
            account = session.get(Account, "account-1")
            assert account is not None
            account.status = AccountStatus.ACTIVE
        role_json = f',"role":"{role}"' if role is not None else ""
        redis_transport[1].return_value = (
            '{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1"'
            f'{role_json},"requires_setup":false}}'
        ).encode()

        used: set[object] = set()

        def execute(command: object, key: object, *args: object, **_kwargs: object) -> object:
            if command == "PTTL":
                return 3600
            if command == "SET":
                assert "NX" in args
                assert "PX" in args
                if key in used:
                    return None
                used.add(key)
                return b"OK"
            if command == "GET" and str(key).endswith(":membership_used"):
                return b"1" if key in used else None
            if command == "GET" and str(key).endswith(":state"):
                return None
            return redis_transport[1].return_value

        redis_transport[1].side_effect = execute
        restored = service.ensure_membership(account_id="account-1", email="Invitee@Example.com", token="token-1")

        assert restored is True
        boundaries["complete_activation"].assert_not_called()
        boundaries["activate"].assert_called_once_with(
            _invitation(account_status="active", role=role, requires_setup=False),
            role=stored_role,
            setup=None,
            create_membership=True,
        )
        boundaries["complete_membership"].assert_called_once_with(
            InvitationLookup(workspace_id=None, email="Invitee@Example.com", token="token-1"),
            "claim-1",
        )
        boundaries["cache"].assert_called_once_with("workspace-1")
        boundaries["sync"].assert_called_once_with("workspace-1", "account-1", operator_account_id=None)
        with sqlite_session_factory() as session:
            account = session.get(Account, "account-1")
            membership = session.scalar(select(TenantAccountJoin))
            assert account is not None
            assert account.id == "account-1"
            assert account.status == AccountStatus.ACTIVE
            assert account.name == "Test User"
            assert membership is not None
            assert membership.role == stored_role
            assert membership.current is True
        check = service.check(InvitationLookup(workspace_id=None, email=None, token="token-1"))
        assert check.is_valid is True
        boundaries["complete_activation"].assert_not_called()

        with sqlite_session_factory.begin() as session:
            session.execute(delete(TenantAccountJoin))
        boundaries["activate"].reset_mock()
        boundaries["claim"].return_value = None
        assert service.ensure_membership(account_id="account-1", email="invitee@example.com", token="token-1") is False
        boundaries["activate"].assert_not_called()
        with sqlite_session_factory() as session:
            assert session.scalar(select(TenantAccountJoin)) is None

        boundaries["claim"].return_value = "claim-1"
        boundaries["membership_consumed"].return_value = True
        with pytest.raises(InvalidInvitationError):
            service.activate(
                ActivationCommand(invitation=InvitationLookup(workspace_id=None, email=None, token="token-1")),
                authenticated_account_id="account-1",
            )
        boundaries["release"].assert_called_once_with(
            InvitationLookup(workspace_id=None, email=None, token="token-1"),
            "claim-1",
        )
        boundaries["complete_activation"].assert_not_called()
        boundaries["activate"].assert_called_once_with(
            _invitation(account_status="active", role=role, requires_setup=False),
            role=stored_role,
            setup=None,
            create_membership=False,
        )
        with sqlite_session_factory() as session:
            assert session.scalar(select(TenantAccountJoin)) is None

    def test_activation_after_restore_keeps_existing_membership(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            account = session.get(Account, "account-1")
            assert account is not None
            account.status = AccountStatus.ACTIVE
        redis_transport[1].return_value = (
            b'{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1",'
            b'"role":"editor","requires_setup":false}'
        )
        used: set[object] = set()

        def execute(command: object, key: object, *_args: object, **_kwargs: object) -> object:
            if command == "PTTL":
                return 3600
            if command == "SET":
                used.add(key)
                return b"OK"
            if command == "GET" and str(key).endswith(":membership_used"):
                return b"1" if key in used else None
            if command == "GET" and str(key).endswith(":state"):
                return None
            return redis_transport[1].return_value

        redis_transport[1].side_effect = execute
        assert service.ensure_membership(account_id="account-1", email="invitee@example.com", token="token-1") is True
        boundaries["cache"].reset_mock()
        boundaries["sync"].reset_mock()
        boundaries["membership_consumed"].return_value = True

        service.activate(
            ActivationCommand(invitation=InvitationLookup(workspace_id=None, email=None, token="token-1")),
            authenticated_account_id="account-1",
        )

        boundaries["complete_activation"].assert_called_once_with(
            InvitationLookup(workspace_id=None, email=None, token="token-1"),
            "claim-1",
        )
        boundaries["cache"].assert_called_once_with("workspace-1")
        boundaries["sync"].assert_called_once_with("workspace-1", "account-1", operator_account_id=None)
        with sqlite_session_factory() as session:
            memberships = session.scalars(select(TenantAccountJoin)).all()
            assert len(memberships) == 1
            assert memberships[0].role == TenantAccountRole.EDITOR
            assert memberships[0].current is True

    def test_existing_membership_is_not_rewritten_and_finalizers_are_replayed(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        sqlite_session_factory: sessionmaker[Session],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        with sqlite_session_factory.begin() as session:
            session.add(
                TenantAccountJoin(tenant_id="workspace-1", account_id="account-1", role=TenantAccountRole.ADMIN)
            )
        redis_transport[1].side_effect = lambda command, key, *_args, **_kwargs: (
            3600
            if command == "PTTL"
            else b"OK"
            if command == "SET"
            else None
            if command == "GET" and str(key).endswith(":state")
            else b'{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1"}'
        )

        assert service.ensure_membership(account_id="account-1", email="invitee@example.com", token="token-1") is True

        boundaries["activate"].assert_called_once()
        boundaries["quota"].assert_not_called()
        boundaries["cache"].assert_called_once_with("workspace-1")
        boundaries["sync"].assert_called_once_with("workspace-1", "account-1", operator_account_id=None)
        with sqlite_session_factory() as session:
            memberships = session.scalars(select(TenantAccountJoin)).all()
            assert len(memberships) == 1
            assert memberships[0].role == TenantAccountRole.ADMIN

    def test_returns_false_when_activation_finds_no_workspace(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        mocker: MockerFixture,
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        redis_transport[1].side_effect = lambda command, key, *_args, **_kwargs: (
            3600
            if command == "PTTL"
            else b"OK"
            if command == "SET"
            else None
            if command == "GET" and str(key).endswith(":state")
            else b'{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1"}'
        )
        mocker.patch.object(service._accounts, "activate", return_value=None)

        assert service.ensure_membership(account_id="account-1", email="invitee@example.com", token="token-1") is False

        boundaries["cache"].assert_not_called()
        boundaries["sync"].assert_not_called()

    def test_account_mismatch_does_not_write_membership_or_consume_token(
        self,
        service: AccountActivationService,
        boundaries: dict[str, MagicMock],
        redis_transport: tuple[RedisClientWrapper, MagicMock],
    ) -> None:
        redis_transport[
            1
        ].return_value = b'{"account_id":"account-1","email":"invitee@example.com","workspace_id":"workspace-1"}'
        assert (
            service.ensure_membership(account_id="different-account", email="invitee@example.com", token="token-1")
            is False
        )
        boundaries["activate"].assert_not_called()
        boundaries["claim"].assert_not_called()
        boundaries["cache"].assert_not_called()
        boundaries["sync"].assert_not_called()
        assert all(args[0] == "GET" for args, _ in redis_transport[1].call_args_list)


class _Capacity:
    def __init__(self) -> None:
        self.full = False
        self.checked: list[tuple[str, str]] = []
        self.locked: list[str] = []
        self.while_waiting_for_lock: Callable[[], None] | None = None

    def acquire(self, workspace_id: str) -> AbstractContextManager[object]:
        self.locked.append(workspace_id)
        if self.while_waiting_for_lock is not None:
            self.while_waiting_for_lock()
        return nullcontext()

    def can_join(self, workspace_id: str, account_id: str) -> bool:
        self.checked.append((workspace_id, account_id))
        return not self.full


@pytest.fixture
def capacity() -> _Capacity:
    return _Capacity()
