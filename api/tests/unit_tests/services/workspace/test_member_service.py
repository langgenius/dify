from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from unittest.mock import Mock, create_autospec

import pytest
from redis import RedisError
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from core.human_input_v2.shared import AccountId, TenantId
from enums import DeploymentEdition
from enums.account import TenantAccountRole as _workspace_member_query_service_TenantAccountRole
from extensions.ext_redis import RedisClientWrapper
from machinery.context import RequestContext
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.account import TenantAccountRole as _member_service_TenantAccountRole
from models.dataset import Dataset
from models.human_input_v2 import HumanInputContactIdentity, HumanInputPlatformContactWorkspaceEntry
from models.model import App, AppMode
from repositories.account_activation_repository import SQLAlchemyAccountActivationRepository
from repositories.human_input_v2.contact import ContactError, ContactErrorCode, ContactType
from repositories.human_input_v2.sqlalchemy_contact_repository import SQLAlchemyContactRepository
from services.account.adapters import (
    BillingAccountActivationEligibility,
    BillingWorkspaceMembershipCache,
    DeploymentWorkspaceInvitePolicy,
    RBACWorkspaceMemberAccessSync,
    RedisInvitationTokenStore,
)
from services.account_activation_service import AccountActivationService
from services.account_errors import AccountNotFoundError, InvalidInvitationError
from services.enterprise import account_deletion_sync
from services.enterprise.rbac_service import RBACService
from services.entities.account_activation_entities import (
    ActivationCommand,
    InvitationLookup,
    InvitationToken,
    PendingWorkspaceInvitation,
)
from services.entities.account_entities import AccountSnapshot
from services.entities.feature_entities import FeatureModel, LicenseLimitationModel, LicenseModel, LimitationModel
from services.errors.base import NoPermissionError
from services.errors.workspace import (
    AccountAlreadyInTenantError,
    CannotOperateSelfError,
    InvalidOwnerTransferCodeError,
    InvalidOwnerTransferEmailError,
    InvalidOwnerTransferTokenError,
    InvalidWorkspaceMemberRoleError,
    MemberNotInTenantError,
    PendingInvitationNotFoundError,
    RoleAlreadyAssignedError,
    WorkspaceAlreadyHasOwnerError,
    WorkspaceInvitationQuotaError,
    WorkspaceNotFoundError,
)
from services.feature_service import FeatureService
from services.rbac.contracts import MemberRolesResponse, Paginated, RBACRole
from services.system_feature_service import SystemFeatureService
from services.workspace import gateways
from services.workspace.contracts import (
    OwnerTransferToken,
    WorkspaceMemberPage,
    WorkspaceMemberRecord,
    WorkspaceMemberRemoval,
    WorkspaceMemberRole,
    WorkspaceMemberRoleSubject,
    WorkspaceMemberSummary,
)
from services.workspace.gateways import (
    DeploymentWorkspaceMemberAccessGateway,
    WorkspaceInvitationGateway,
)
from services.workspace.member_service import (
    OwnerTransferGateway,
    WorkspaceInvitationService,
    WorkspaceMemberQueryService,
    WorkspaceMemberService,
    WorkspaceOwnerTransferService,
)
from tests.helpers.unit.account_domain import AccountDomain
from tests.helpers.unit.redis_commands import RedisCommandEmulator

"""Membership and invitation behavior across the application/persistence boundary."""


class _StoreInvitationLinks:
    def __init__(self, tokens: RedisInvitationTokenStore) -> None:
        self._tokens = tokens
        self.locked: list[str] = []

    def acquire(self, workspace_id: str) -> AbstractContextManager[object]:
        self.locked.append(workspace_id)
        return nullcontext()

    def revoke_pending(self, workspace_id: str, email: str, *, account_id: str | None, keep_token: str | None) -> None:
        self._tokens.revoke_pending(workspace_id, email, account_id=account_id, keep_token=keep_token)

    def can_join(self, workspace_id: str, account_id: str) -> bool:
        return bool(workspace_id and account_id)


@dataclass(frozen=True)
class RoleAssignment:
    tenant_id: str
    account_id: str | None
    member_account_id: str
    role_ids: list[str]


@dataclass
class RecordedRoleAssignments:
    calls: list[RoleAssignment] = field(default_factory=list)
    failure: Exception | None = None
    on_apply: Callable[..., None] | None = None

    def __call__(
        self, *, tenant_id: str, account_id: str | None, member_account_id: str, role_ids: list[str]
    ) -> MemberRolesResponse:
        self.calls.append(RoleAssignment(tenant_id, account_id, member_account_id, list(role_ids)))
        if self.failure:
            raise self.failure
        if self.on_apply:
            self.on_apply(
                tenant_id=tenant_id, account_id=account_id, member_account_id=member_account_id, role_ids=role_ids
            )
        return MemberRolesResponse(account_id=member_account_id)


class TestMemberServiceCases:
    @staticmethod
    def test_active_role_rechecks_account_status(
        account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session
    ) -> None:
        workspace_id, _, member_id = members
        member = sqlite_session.get_one(Account, member_id)
        member.status = AccountStatus.ACTIVE
        sqlite_session.commit()
        assert account_domain.members.require_active_role(workspace_id, member_id) == TenantAccountRole.NORMAL

        member.status = AccountStatus.BANNED
        sqlite_session.commit()
        with pytest.raises(AccountNotFoundError):
            account_domain.members.require_active_role(workspace_id, member_id)

    @staticmethod
    @pytest.mark.parametrize("existing_member", [True, False])
    def test_join_rejects_a_second_owner_without_changing_membership(
        account_domain: AccountDomain, members: tuple[str, str, str], existing_member: bool
    ) -> None:
        workspace_id, owner_id, member_id = members
        if existing_member:
            account = account_domain.accounts.get_account_by_id(member_id)
            assert account is not None
        else:
            account = account_domain.accounts.create_account("new-owner@example.com", "New owner", "en-US")

        with pytest.raises(WorkspaceAlreadyHasOwnerError, match="Tenant already has an owner"):
            account_domain.members.join_member(
                workspace_id=workspace_id,
                account_id=account.id,
                email=account.email,
                role=_member_service_TenantAccountRole.OWNER,
                operator_account_id=owner_id,
            )

        assert account_domain.members.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER
        assert account_domain.members.get_role(workspace_id, account.id) == (
            _member_service_TenantAccountRole.NORMAL if existing_member else None
        )
        account_domain.access.membership_changed.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize("status", ["pending", "active"])
    def test_removal_keeps_the_account(
        account_domain: AccountDomain,
        sqlite_session: Session,
        members: tuple[str, str, str],
        status: str,
    ) -> None:
        workspace_id, owner_id, member_id = members
        member = sqlite_session.get(Account, member_id)
        assert member is not None
        member.status = AccountStatus(status)
        sqlite_session.commit()
        sqlite_session.expunge_all()

        account_domain.members.remove(workspace_id, member_id, owner_id)

        assert sqlite_session.get(Account, member_id) is not None
        assert account_domain.members.get_role(workspace_id, member_id) is None
        account_domain.access.member_removed.assert_called_once()

    @staticmethod
    @pytest.mark.parametrize("keep", [False, True])
    def test_member_removal_applies_platform_contact_preference(
        account_domain: AccountDomain,
        sqlite_session: Session,
        members: tuple[str, str, str],
        keep: bool,
        config_overrides: Callable[..., None],
    ) -> None:
        workspace_id, owner_id, member_id = members
        other_workspace = Tenant(name="Other workspace")
        sqlite_session.add(other_workspace)
        contacts = SQLAlchemyContactRepository(sqlite_session)
        current = contacts.get_contact_by_account_id(TenantId(workspace_id), AccountId(member_id))
        assert current is not None
        contact_id = current.id
        sqlite_session.commit()
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        account_domain.access.rbac_enabled = True
        account_domain.access.permission_keys.return_value = {"workspace.member.manage", "contact.manage"}
        account_domain.access.owner_id.return_value = owner_id

        account_domain.members.remove(workspace_id, member_id, owner_id, keep_as_platform_contact=keep)

        assert account_domain.members.get_role(workspace_id, member_id) is None
        assert contacts.get_contacts_by_id(TenantId(other_workspace.id), contact_id) is None
        contact = contacts.get_contacts_by_id(TenantId(workspace_id), contact_id)
        if keep:
            assert contact is not None
            assert contact.id == contact_id
            assert contact.type is ContactType.PLATFORM
        else:
            assert contact is None

    @staticmethod
    def test_removing_rejoined_member_clears_only_this_workspaces_platform_entry(
        account_domain: AccountDomain,
        sqlite_session: Session,
        members: tuple[str, str, str],
        config_overrides: Callable[..., None],
    ) -> None:
        workspace_id, owner_id, member_id = members
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        account_domain.members.remove(workspace_id, member_id, owner_id, keep_as_platform_contact=True)

        contacts = SQLAlchemyContactRepository(sqlite_session)
        retained = contacts.get_contact_by_account_id(TenantId(workspace_id), AccountId(member_id))
        assert retained is not None
        assert retained.type is ContactType.PLATFORM
        other_workspace = Tenant(name="Other workspace")
        sqlite_session.add(other_workspace)
        contacts.create_platform_entry(TenantId(other_workspace.id), retained.id, AccountId(owner_id))
        sqlite_session.commit()

        account_domain.members.join_member(
            workspace_id=workspace_id,
            account_id=member_id,
            email="member@example.com",
            role=TenantAccountRole.NORMAL,
            operator_account_id=owner_id,
        )
        account_domain.members.remove(workspace_id, member_id, owner_id, keep_as_platform_contact=False)

        assert account_domain.members.get_role(workspace_id, member_id) is None
        assert contacts.get_contacts_by_id(TenantId(workspace_id), retained.id) is None
        other_contact = contacts.get_contacts_by_id(TenantId(other_workspace.id), retained.id)
        assert other_contact is not None
        assert other_contact.type is ContactType.PLATFORM

    @staticmethod
    @pytest.mark.parametrize("keep", [False, True])
    def test_failed_membership_deletion_rolls_back_platform_entry_change(
        account_domain: AccountDomain,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        members: tuple[str, str, str],
        keep: bool,
        config_overrides: Callable[..., None],
    ) -> None:
        workspace_id, owner_id, member_id = members
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        contacts = SQLAlchemyContactRepository(sqlite_session)
        contact = contacts.get_contact_by_account_id(TenantId(workspace_id), AccountId(member_id))
        assert contact is not None
        if not keep:
            contacts.create_platform_entry(TenantId(workspace_id), contact.id, AccountId(owner_id))
            sqlite_session.commit()

        def fail_membership_delete(session: Session, *_: object) -> None:
            if any(isinstance(obj, TenantAccountJoin) for obj in session.deleted):
                raise RuntimeError("Membership deletion failed")

        event.listen(sqlite_session_factory, "before_flush", fail_membership_delete)
        try:
            with pytest.raises(RuntimeError, match="Membership deletion failed"):
                account_domain.members.remove(workspace_id, member_id, owner_id, keep_as_platform_contact=keep)
        finally:
            event.remove(sqlite_session_factory, "before_flush", fail_membership_delete)

        assert account_domain.members.get_role(workspace_id, member_id) == TenantAccountRole.NORMAL
        entry = sqlite_session.scalar(
            select(HumanInputPlatformContactWorkspaceEntry.id).where(
                HumanInputPlatformContactWorkspaceEntry.tenant_id == workspace_id,
                HumanInputPlatformContactWorkspaceEntry.contact_id == contact.id,
            )
        )
        assert (entry is not None) == (not keep)
        account_domain.access.member_removed.assert_not_called()

    @staticmethod
    def test_retaining_a_missing_contact_fails_without_removing_member(
        account_domain: AccountDomain,
        sqlite_session: Session,
        members_without_contact: tuple[str, str, str],
        config_overrides: Callable[..., None],
    ) -> None:
        workspace_id, owner_id, member_id = members_without_contact
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)

        with pytest.raises(ContactError) as exc:
            account_domain.members.remove(workspace_id, member_id, owner_id, keep_as_platform_contact=True)

        assert exc.value.code is ContactErrorCode.NOT_FOUND
        assert account_domain.members.get_role(workspace_id, member_id) == TenantAccountRole.NORMAL
        assert (
            sqlite_session.scalar(
                select(HumanInputContactIdentity.id).where(HumanInputContactIdentity.account_id == member_id)
            )
            is None
        )

    @staticmethod
    @pytest.mark.parametrize(("keep", "existing_entry"), [(True, False), (False, True)])
    def test_removal_without_central_im_management_skips_platform_contacts(
        account_domain: AccountDomain,
        sqlite_session: Session,
        members: tuple[str, str, str],
        keep: bool,
        existing_entry: bool,
        config_overrides: Callable[..., None],
    ) -> None:
        workspace_id, owner_id, member_id = members
        contacts = SQLAlchemyContactRepository(sqlite_session)
        contact = contacts.get_contact_by_account_id(TenantId(workspace_id), AccountId(member_id))
        assert contact is not None
        if existing_entry:
            contacts.create_platform_entry(TenantId(workspace_id), contact.id, AccountId(owner_id))
            sqlite_session.commit()
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        account_domain.access.rbac_enabled = True
        account_domain.access.owner_id.return_value = owner_id
        account_domain.access.permission_keys.return_value = {"workspace.member.manage"}

        account_domain.members.remove(workspace_id, member_id, owner_id, keep_as_platform_contact=keep)

        assert account_domain.members.get_role(workspace_id, member_id) is None
        remaining = contacts.get_contacts_by_id(TenantId(workspace_id), contact.id)
        assert (remaining is not None) == existing_entry

    @staticmethod
    def test_contact_retention_requires_contact_permission(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        config_overrides: Callable[..., None],
    ) -> None:
        workspace_id, owner_id, member_id = members
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        account_domain.access.rbac_enabled = True
        account_domain.access.permission_keys.return_value = {"workspace.member.manage"}

        with pytest.raises(NoPermissionError):
            account_domain.members.remove(workspace_id, member_id, owner_id, keep_as_platform_contact=True)

        assert account_domain.members.get_role(workspace_id, member_id) == TenantAccountRole.NORMAL
        account_domain.access.revoke_pending_invitations.assert_not_called()
        account_domain.delivery.revoke_pending.assert_not_called()

    @staticmethod
    def test_removing_a_pending_member_retires_only_this_workspaces_links(
        account_domain: AccountDomain,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        members: tuple[str, str, str],
        redis_transport: tuple[RedisClientWrapper, Mock],
    ) -> None:
        workspace_id, owner_id, member_id = members
        member = sqlite_session.get(Account, member_id)
        assert member is not None
        member.status = AccountStatus.PENDING
        other = Tenant(name="Other workspace")
        sqlite_session.add(other)
        sqlite_session.commit()
        other_id, email = other.id, member.email
        redis = RedisCommandEmulator()
        redis_transport[1].side_effect = redis
        tokens = RedisInvitationTokenStore(redis=redis_transport[0])
        indexed_link = tokens.create(InvitationToken(member_id, email, workspace_id, "editor", True))
        email_hash = sha256(email.encode()).hexdigest()
        redis.values[f"member_invite_token:{workspace_id}, {email_hash}:legacy"] = member_id.encode()
        other_link = tokens.create(InvitationToken(member_id, email, other_id, "editor", True))
        links = _StoreInvitationLinks(tokens)
        service = WorkspaceMemberService(
            begin_member_removal=account_domain.begin_member_removal,
            workspaces=account_domain.workspaces,
            accounts=account_domain.repository,
            access=account_domain.access,
            invitation_links=links,
        )
        activation = AccountActivationService(
            tokens=tokens,
            accounts=SQLAlchemyAccountActivationRepository(sqlite_session_factory),
            workspace_policy=DeploymentWorkspaceInvitePolicy(),
            eligibility=BillingAccountActivationEligibility(enabled=False),
            membership_cache=BillingWorkspaceMembershipCache(enabled=False),
            member_access_sync=RBACWorkspaceMemberAccessSync(enabled=False),
            invitation_admission=account_domain.delivery,
            capacity=links,
        )

        def accept(lookup: InvitationLookup) -> None:
            activation.activate(
                ActivationCommand(invitation=lookup, name="Member", interface_language="en-US", timezone="UTC"),
                authenticated_account_id=None,
            )

        service.remove(workspace_id, member_id, owner_id)

        assert links.locked == [workspace_id]
        with pytest.raises(InvalidInvitationError):
            accept(InvitationLookup(workspace_id=None, email=None, token=indexed_link))
        with pytest.raises(InvalidInvitationError):
            accept(InvitationLookup(workspace_id=workspace_id, email=email, token="legacy"))
        assert service.get_role(workspace_id, member_id) is None
        assert [invitation.email for invitation in tokens.list_pending(other_id)] == [email]
        accept(InvitationLookup(workspace_id=None, email=None, token=other_link))
        assert service.get_role(other_id, member_id) == TenantAccountRole.EDITOR

    @staticmethod
    @pytest.mark.parametrize("action", ["add", "remove", "update"])
    def test_self_operations_and_non_administrators_are_denied(
        account_domain: AccountDomain, members: tuple[str, str, str], action: str
    ) -> None:
        workspace_id, owner_id, member_id = members
        with pytest.raises(CannotOperateSelfError):
            account_domain.members.check_permission(workspace_id, owner_id, owner_id, action)
        with pytest.raises(NoPermissionError):
            account_domain.members.check_permission(workspace_id, member_id, owner_id, action)

    @staticmethod
    def test_owner_transfer_demotes_previous_owner(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, member_id = members
        account_domain.members.update_role(workspace_id, member_id, "owner", owner_id)
        assert account_domain.members.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.NORMAL
        assert account_domain.members.get_role(workspace_id, member_id) == _member_service_TenantAccountRole.OWNER

    @staticmethod
    @pytest.mark.parametrize("new_role", ["normal", "owner"])
    def test_admin_cannot_change_owner_or_promote_owner(
        account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session, new_role: str
    ) -> None:
        workspace_id, owner_id, member_id = members
        membership = sqlite_session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == member_id))
        assert membership is not None
        membership.role = _member_service_TenantAccountRole.ADMIN
        sqlite_session.commit()
        with pytest.raises(NoPermissionError):
            account_domain.members.update_role(workspace_id, owner_id, new_role, member_id)

    @staticmethod
    def test_unchanged_role_does_not_sync(account_domain: AccountDomain, members: tuple[str, str, str]) -> None:
        workspace_id, owner_id, member_id = members
        with pytest.raises(RoleAlreadyAssignedError):
            account_domain.members.update_role(workspace_id, member_id, "normal", owner_id)
        account_domain.access.change_role.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize("role", ["invalid", "dataset_operator"])
    def test_role_policy_prevents_persistence_and_rbac_changes(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        config_overrides: Callable[..., None],
        role: str,
    ) -> None:
        config_overrides(DATASET_OPERATOR_ENABLED=False)
        account_domain.access.ensure_role_enabled.side_effect = DeploymentWorkspaceMemberAccessGateway(
            invitations=create_autospec(RedisInvitationTokenStore, instance=True)
        ).ensure_role_enabled
        workspace_id, owner_id, member_id = members

        with pytest.raises(InvalidWorkspaceMemberRoleError):
            account_domain.members.update_role(workspace_id, member_id, role, owner_id)

        assert account_domain.members.get_role(workspace_id, member_id) == _member_service_TenantAccountRole.NORMAL
        account_domain.access.change_role.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize("operation", ["remove", "update_role"])
    @pytest.mark.parametrize("account_exists", [True, False])
    def test_member_operations_distinguish_missing_account_from_missing_membership(
        account_domain: AccountDomain, members: tuple[str, str, str], operation: str, account_exists: bool
    ) -> None:
        workspace_id, owner_id, _ = members
        account_id = "00000000-0000-0000-0000-000000000000"
        if account_exists:
            account_id = account_domain.accounts.create_account("outsider@example.com", "Outsider", "en-US").id

        error = MemberNotInTenantError if account_exists else AccountNotFoundError
        if operation == "remove":
            with pytest.raises(error):
                account_domain.members.remove(workspace_id, account_id, owner_id)
        else:
            with pytest.raises(error):
                account_domain.members.update_role(workspace_id, account_id, "editor", owner_id)

        account_domain.access.member_removed.assert_not_called()
        account_domain.access.change_role.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize(
        ("permission", "owner", "allowed"), [(True, False, True), (False, False, False), (True, True, False)]
    )
    def test_rbac_member_removal_uses_permissions_and_owner_protection(
        account_domain: AccountDomain, members: tuple[str, str, str], permission: bool, owner: bool, allowed: bool
    ) -> None:
        workspace_id, owner_id, member_id = members
        account_domain.access.rbac_enabled = True
        account_domain.access.permission_keys.return_value = {"workspace.member.manage"} if permission else set()
        account_domain.access.is_owner.return_value = owner
        account_domain.access.owner_id.return_value = owner_id
        if allowed:
            account_domain.members.remove(workspace_id, member_id, owner_id)
            assert account_domain.members.get_role(workspace_id, member_id) is None
        else:
            with pytest.raises(NoPermissionError):
                account_domain.members.remove(workspace_id, member_id, owner_id)

    @staticmethod
    def test_new_email_invitation_does_not_join_until_activation(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        """Inviting a new email creates a pending account, not a membership or personal workspace."""
        workspace_id, owner_id, _ = members
        result = account_domain.invitations.invite(
            RequestContext("request", None, owner_id, workspace_id), "New@Example.com", "en-US", "editor"
        )
        assert result.token == "invitation-token"
        assert result.email == "new@example.com"
        assert result.workspace_id == workspace_id
        assert result.role == "editor"
        invitee = account_domain.repository.find_by_email("new@example.com")
        assert invitee is not None
        assert result.account_id == invitee.id
        assert invitee.status == "pending"
        assert invitee.first_workspace_created_at is None
        assert account_domain.workspaces.list_ids_for_account(invitee.id) == ()
        assert account_domain.members.get_role(workspace_id, invitee.id) is None
        assert account_domain.workspaces.find_membership(invitee.id, workspace_id) is None
        invitation = account_domain.delivery.create.call_args.args[0]
        assert invitation.requires_setup is True
        assert invitation.role == "editor"
        assert invitation.email == "new@example.com"
        account_domain.delivery.create.assert_called_once()
        account_domain.delivery.acquire.assert_called_once_with(workspace_id)

    @staticmethod
    @pytest.mark.parametrize(
        ("existing_account", "preference", "hint", "expected_locale"),
        [
            pytest.param(True, "ja-JP", "zh-Hans", "ja-JP", id="recipient-preference"),
            pytest.param(True, None, "ja-JP", "ja-JP", id="recipient-without-preference"),
            pytest.param(False, None, "ja_JP", "ja_JP", id="new-recipient-hint"),
            pytest.param(False, None, None, "en-US", id="default"),
        ],
    )
    def test_invitation_enqueues_selected_locale(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        sqlite_session: Session,
        redis_transport: tuple[RedisClientWrapper, Mock],
        monkeypatch: pytest.MonkeyPatch,
        existing_account: bool,
        preference: str | None,
        hint: str | None,
        expected_locale: str,
    ) -> None:
        workspace_id, owner_id, _ = members
        email = "invitee@example.com"
        if existing_account:
            sqlite_session.add(Account(name="Invitee", email=email, interface_language=preference))
            sqlite_session.commit()
        redis, _commands = redis_transport
        gateway = WorkspaceInvitationGateway(tokens=RedisInvitationTokenStore(redis=redis), redis=redis)
        account_domain.delivery.send.side_effect = gateway.send
        enqueued_languages: list[str] = []

        def record_enqueue(*, language: str, **_payload: str) -> None:
            enqueued_languages.append(language)

        monkeypatch.setattr("services.workspace.gateways.send_invite_member_mail_task.delay", record_enqueue)

        account_domain.invitations.invite(RequestContext("request", None, owner_id, workspace_id), email, hint)

        assert enqueued_languages == [expected_locale]

    @staticmethod
    def test_reinvitation_retires_earlier_links_after_the_new_one_is_sent(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, _ = members
        owner = RequestContext("request", None, owner_id, workspace_id)
        account_domain.invitations.invite(owner, "new@example.com", None, "normal")
        account_domain.delivery.reset_mock()

        account_domain.invitations.invite(owner, "New@Example.com", None, "editor")

        names = [name for name, *_ in account_domain.delivery.mock_calls]
        assert names.index("create") < names.index("send") < names.index("revoke_pending")
        invitee = account_domain.repository.find_by_email("new@example.com")
        assert invitee is not None
        account_domain.delivery.revoke_pending.assert_called_once_with(
            workspace_id, "new@example.com", account_id=invitee.id, keep_token="invitation-token"
        )
        assert account_domain.delivery.create.call_args.args[0].role == "editor"

    @staticmethod
    @pytest.mark.parametrize("failing_step", ["create", "send"])
    def test_failed_resend_keeps_the_earlier_link(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        redis_transport: tuple[RedisClientWrapper, Mock],
        failing_step: str,
    ) -> None:
        workspace_id, owner_id, _ = members
        redis = RedisCommandEmulator()
        redis_transport[1].side_effect = redis
        gateway = WorkspaceInvitationGateway(
            tokens=RedisInvitationTokenStore(redis=redis_transport[0]), redis=redis_transport[0]
        )
        tokens = RedisInvitationTokenStore(redis=redis_transport[0])
        account_domain.delivery.create.side_effect = gateway.create
        account_domain.delivery.revoke_pending.side_effect = gateway.revoke_pending
        account_domain.delivery.discard.side_effect = gateway.discard
        owner = RequestContext("request", None, owner_id, workspace_id)
        earlier = account_domain.invitations.invite(owner, "new@example.com", None, "normal").token
        assert earlier is not None
        if failing_step == "create":
            redis.failing.add("ZADD")
        else:
            account_domain.delivery.send.side_effect = RuntimeError("mail queue unavailable")

        with pytest.raises((RedisError, RuntimeError)):
            account_domain.invitations.invite(owner, "new@example.com", None, "editor")

        live = tokens.find(InvitationLookup(workspace_id=None, email=None, token=earlier))
        assert live is not None
        assert [invitation.role for invitation in tokens.list_pending(workspace_id)] == [TenantAccountRole.NORMAL]

    @staticmethod
    def test_pending_invitations_include_new_email_invitations(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, _ = members
        owner = RequestContext("request", None, owner_id, workspace_id)
        result = account_domain.invitations.invite(owner, "new@example.com", None, "normal")
        invitation = PendingWorkspaceInvitation(
            result.account_id, "new@example.com", TenantAccountRole.NORMAL, datetime(2026, 12, 1, tzinfo=UTC)
        )
        account_domain.delivery.list_pending.return_value = (invitation,)

        assert account_domain.invitations.list_pending(owner) == (invitation,)

    @staticmethod
    def test_revoking_a_live_invitation_requires_member_management(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, member_id = members
        owner = RequestContext("request", None, owner_id, workspace_id)
        account_domain.delivery.acquire.return_value = nullcontext()
        result = account_domain.invitations.invite(owner, "new@example.com", None, "normal")
        account_domain.delivery.list_pending.return_value = (
            PendingWorkspaceInvitation(
                result.account_id, "new@example.com", TenantAccountRole.NORMAL, datetime(2026, 12, 1, tzinfo=UTC)
            ),
        )
        account_domain.delivery.revoke_pending.reset_mock()

        with pytest.raises(NoPermissionError):
            account_domain.invitations.revoke_pending(
                RequestContext("request", None, member_id, workspace_id), "new@example.com"
            )
        account_domain.delivery.revoke_pending.assert_not_called()

        with pytest.raises(PendingInvitationNotFoundError):
            account_domain.invitations.revoke_pending(owner, "unknown@example.com")
        account_domain.delivery.revoke_pending.assert_not_called()

        account_domain.invitations.revoke_pending(owner, "New@Example.com")
        account_domain.delivery.revoke_pending.assert_called_once_with(
            workspace_id, "new@example.com", account_id=result.account_id, keep_token=None
        )

    @staticmethod
    def test_active_invitee_must_accept_before_joining(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, regular_member_id = members
        owner = RequestContext("request", None, owner_id, workspace_id)
        account = account_domain.accounts.create_account("new@example.com", "New", "en-US")
        account_domain.invitations.invite(owner, account.email, None, "editor")
        account_domain.delivery.create.assert_called_once()
        assert account_domain.members.get_role(workspace_id, account.id) is None
        assert account_domain.delivery.create.call_args.args[0].requires_setup is False

        invitation = PendingWorkspaceInvitation(
            account.id, account.email, TenantAccountRole.EDITOR, datetime(2026, 12, 1, tzinfo=UTC)
        )
        account_domain.delivery.list_pending.return_value = (invitation,)
        with pytest.raises(NoPermissionError):
            account_domain.invitations.list_pending(RequestContext("request", None, regular_member_id, workspace_id))
        account_domain.delivery.list_pending.assert_not_called()
        assert account_domain.invitations.list_pending(owner) == (invitation,)
        account_domain.delivery.list_pending.assert_called_once_with(workspace_id)

        account_domain.members.join_member(
            workspace_id=workspace_id,
            account_id=account.id,
            email=account.email,
            role=TenantAccountRole.EDITOR,
            operator_account_id=None,
        )
        assert account_domain.invitations.list_pending(owner) == ()
        account_domain.delivery.list_pending.return_value = ()
        assert account_domain.invitations.list_pending(owner) == ()

    @staticmethod
    def test_pending_invitation_disappears_when_recipient_email_changes(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, _ = members
        owner = RequestContext("request", None, owner_id, workspace_id)
        account = account_domain.accounts.create_account("previous@example.com", "Invitee", "en-US")
        invitation = PendingWorkspaceInvitation(
            account.id, account.email, TenantAccountRole.EDITOR, datetime(2026, 12, 1, tzinfo=UTC)
        )
        account_domain.delivery.list_pending.return_value = (invitation,)
        assert account_domain.invitations.list_pending(owner) == (invitation,)

        account_domain.accounts.set_email(account.id, "updated@example.com")

        assert account_domain.invitations.list_pending(owner) == ()

    @staticmethod
    def test_pending_member_can_be_reinvited(
        account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session
    ) -> None:
        workspace_id, owner_id, member_id = members
        account = sqlite_session.get(Account, member_id)
        assert account is not None
        account.status = AccountStatus.PENDING
        sqlite_session.commit()
        account_domain.invitations.invite(RequestContext("request", None, owner_id, workspace_id), account.email, None)
        assert account_domain.delivery.create.call_args.args[0].requires_setup is True

    @staticmethod
    def test_rbac_invite_adds_an_account_from_another_workspace_without_a_link(
        account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session
    ) -> None:
        workspace_id, owner_id, _ = members
        account = Account(name="Elsewhere", email="elsewhere@example.com", status=AccountStatus.ACTIVE)
        sqlite_session.add(account)
        sqlite_session.commit()
        account_domain.access.rbac_enabled = True
        account_domain.access.permission_keys.return_value = {"workspace.member.manage"}
        account_domain.access.builtin_role_id.return_value = "editor-role-id"

        invitation = account_domain.invitations.invite(
            RequestContext("request", None, owner_id, workspace_id), account.email, None, "editor"
        )

        assert (invitation.account_id, invitation.role, invitation.token) == (account.id, "editor", None)
        assert account_domain.members.get_role(workspace_id, account.id) is not None
        account_domain.delivery.create.assert_not_called()
        account_domain.delivery.send.assert_not_called()

    @staticmethod
    def test_rbac_invite_activates_uninitialized_account_without_a_link(
        account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session
    ) -> None:
        workspace_id, owner_id, _ = members
        account = Account(
            name="Uninitialized",
            email="uninitialized@example.com",
            status=AccountStatus.UNINITIALIZED,
        )
        sqlite_session.add(account)
        sqlite_session.commit()
        account_domain.access.rbac_enabled = True
        account_domain.access.permission_keys.return_value = {"workspace.member.manage"}
        account_domain.access.builtin_role_id.return_value = "editor-role-id"

        invitation = account_domain.invitations.invite(
            RequestContext("request", None, owner_id, workspace_id), account.email, None, "editor"
        )

        assert (invitation.account_id, invitation.role, invitation.token) == (account.id, "editor", None)
        assert account_domain.members.get_role(workspace_id, account.id) is not None
        account_domain.delivery.create.assert_not_called()
        account_domain.delivery.send.assert_not_called()
        sqlite_session.expire_all()
        persisted = sqlite_session.get(Account, account.id)
        assert persisted is not None
        assert persisted.status == AccountStatus.ACTIVE
        assert persisted.initialized_at is not None

    @staticmethod
    def test_active_member_is_reported_without_sending_invitation(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, _ = members
        with pytest.raises(AccountAlreadyInTenantError):
            account_domain.invitations.invite(
                RequestContext("request", None, owner_id, workspace_id), "member@example.com", None
            )
        account_domain.delivery.send.assert_not_called()

    @staticmethod
    def test_removal_transfers_maintainers_only_in_the_target_workspace(
        account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session
    ) -> None:
        workspace_id, owner_id, member_id = members
        other = Tenant(name="Other workspace")
        sqlite_session.add(other)
        apps = [
            App(
                tenant_id=tenant_id,
                name="App",
                mode=AppMode.CHAT,
                maintainer=member_id,
                enable_site=True,
                enable_api=True,
                max_active_requests=0,
            )
            for tenant_id in (workspace_id, other.id)
        ]
        datasets = [
            Dataset(tenant_id=tenant_id, name="Dataset", created_by=member_id, maintainer=member_id)
            for tenant_id in (workspace_id, other.id)
        ]
        sqlite_session.add_all([*apps, *datasets])
        sqlite_session.commit()

        account_domain.members.remove(workspace_id, member_id, owner_id)

        sqlite_session.expire_all()
        assert [app.maintainer for app in apps] == [owner_id, member_id]
        assert [dataset.maintainer for dataset in datasets] == [owner_id, member_id]

    @staticmethod
    def test_community_invitation_continues_after_a_historical_duplicate_email(
        account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session
    ) -> None:
        workspace_id, owner_id, _ = members
        sqlite_session.add_all(
            [
                Account(name="First", email="duplicate@example.com"),
                Account(name="Second", email="duplicate@example.com"),
            ]
        )
        sqlite_session.commit()
        account_domain.delivery.acquire.return_value = nullcontext()

        results = account_domain.invitations.invite_many(
            RequestContext("request", None, owner_id, workspace_id),
            emails=["duplicate@example.com", "valid@example.com"],
            language=None,
            role="normal",
        )

        assert [result.status for result in results] == ["failed", "success"]
        account_domain.delivery.check_capacity.assert_not_called()
        account_domain.delivery.send.assert_called_once()
        assert account_domain.repository.find_by_email("valid@example.com") is not None

    @staticmethod
    def test_bulk_invitation_counts_new_accounts_and_members_before_writing(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        monkeypatch: pytest.MonkeyPatch,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        monkeypatch.setattr(FeatureService, "get_features", Mock(return_value=FeatureModel()))
        monkeypatch.setattr(
            SystemFeatureService,
            "get_license",
            Mock(return_value=LicenseModel(seats=LicenseLimitationModel(enabled=True, size=3, limit=3))),
        )
        redis = create_autospec(RedisClientWrapper, instance=True)
        gateway = WorkspaceInvitationGateway(tokens=RedisInvitationTokenStore(redis=redis), redis=redis)
        workspace_id, owner_id, _ = members
        account_domain.accounts.create_account("outside@example.com", "Outside", "en-US")
        account_domain.delivery.acquire.return_value = nullcontext()
        account_domain.delivery.check_capacity.side_effect = gateway.check_capacity
        account_domain.delivery.requires_capacity_check = True

        with pytest.raises(WorkspaceInvitationQuotaError) as error:
            account_domain.invitations.invite_many(
                RequestContext("request", None, owner_id, workspace_id),
                emails=["new@example.com", "outside@example.com", "member@example.com"],
                language=None,
                role="normal",
            )

        assert error.value.seats is True
        account_domain.delivery.check_capacity.assert_called_once_with(
            workspace_id, current_members=2, pending_invitations=0, new_members=2, new_accounts=1
        )
        assert account_domain.repository.find_by_email("new@example.com") is None
        account_domain.delivery.create.assert_not_called()

    @staticmethod
    def test_bulk_invitation_reserves_seats_for_live_invitations(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        monkeypatch: pytest.MonkeyPatch,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

        def get_features(*, tenant_id: str, exclude_vector_space: bool) -> FeatureModel:
            assert exclude_vector_space
            assert tenant_id == workspace_id
            return FeatureModel(members=LimitationModel(limit=4))

        monkeypatch.setattr(FeatureService, "get_features", get_features)
        redis = create_autospec(RedisClientWrapper, instance=True)
        gateway = WorkspaceInvitationGateway(tokens=RedisInvitationTokenStore(redis=redis), redis=redis)
        workspace_id, owner_id, _ = members
        reinvited = account_domain.accounts.create_account("reinvited@example.com", "Reinvited", "en-US")
        waiting = account_domain.accounts.create_account("waiting@example.com", "Waiting", "en-US")
        account_domain.delivery.list_pending.return_value = tuple(
            PendingWorkspaceInvitation(
                account.id, account.email, TenantAccountRole.NORMAL, datetime(2026, 12, 1, tzinfo=UTC)
            )
            for account in (reinvited, waiting)
        )
        account_domain.delivery.acquire.return_value = nullcontext()
        account_domain.delivery.check_capacity.side_effect = gateway.check_capacity
        account_domain.delivery.requires_capacity_check = True
        owner = RequestContext("request", None, owner_id, workspace_id)

        results = account_domain.invitations.invite_many(
            owner, emails=["Reinvited@example.com"], language=None, role="normal"
        )
        assert [result.status for result in results] == ["success"]
        account_domain.delivery.check_capacity.assert_not_called()

        with pytest.raises(WorkspaceInvitationQuotaError):
            account_domain.invitations.invite_many(
                owner, emails=["reinvited@example.com", "new@example.com"], language=None, role="normal"
            )
        account_domain.delivery.check_capacity.assert_called_once_with(
            workspace_id, current_members=2, pending_invitations=2, new_members=1, new_accounts=1
        )
        assert account_domain.repository.find_by_email("new@example.com") is None

    @staticmethod
    def test_revoking_a_legacy_pending_member_removes_the_membership_and_its_links(
        account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session
    ) -> None:
        workspace_id, owner_id, member_id = members
        member = sqlite_session.get(Account, member_id)
        assert member is not None
        member.status = AccountStatus.PENDING
        sqlite_session.commit()

        account_domain.invitations.revoke_pending(
            RequestContext("request", None, owner_id, workspace_id), "Member@Example.com"
        )

        account_domain.delivery.acquire.assert_called_once_with(workspace_id)
        account_domain.delivery.revoke_pending.assert_called_once_with(
            workspace_id, "member@example.com", account_id=member_id, keep_token=None
        )
        assert account_domain.members.get_role(workspace_id, member_id) is None
        assert account_domain.repository.get(member_id) is not None

    @staticmethod
    def test_revoking_never_removes_an_active_member(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, member_id = members

        with pytest.raises(PendingInvitationNotFoundError):
            account_domain.invitations.revoke_pending(
                RequestContext("request", None, owner_id, workspace_id), "member@example.com"
            )

        account_domain.delivery.revoke_pending.assert_not_called()
        assert account_domain.members.get_role(workspace_id, member_id) == TenantAccountRole.NORMAL

    @staticmethod
    def test_single_invitation_uses_the_locked_invitation_aware_admission(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, _ = members
        waiting = account_domain.accounts.create_account("waiting@example.com", "Waiting", "en-US")
        account_domain.delivery.list_pending.return_value = (
            PendingWorkspaceInvitation(
                waiting.id, waiting.email, TenantAccountRole.NORMAL, datetime(2026, 12, 1, tzinfo=UTC)
            ),
        )
        account_domain.delivery.requires_capacity_check = True
        account_domain.delivery.check_capacity.side_effect = WorkspaceInvitationQuotaError()

        with pytest.raises(WorkspaceInvitationQuotaError):
            account_domain.invitations.invite(
                RequestContext("request", None, owner_id, workspace_id), "new@example.com", None, "normal"
            )

        account_domain.delivery.acquire.assert_called_once_with(workspace_id)
        account_domain.delivery.check_capacity.assert_called_once_with(
            workspace_id, current_members=2, pending_invitations=1, new_members=1, new_accounts=1
        )
        account_domain.delivery.create.assert_not_called()
        assert account_domain.repository.find_by_email("new@example.com") is None

    @staticmethod
    def test_link_that_cannot_be_indexed_is_reported_failed_and_not_mailed(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, _ = members
        account_domain.delivery.create.side_effect = [RedisError("index unavailable"), "invitation-token"]

        results = account_domain.invitations.invite_many(
            RequestContext("request", None, owner_id, workspace_id),
            emails=["first@example.com", "second@example.com"],
            language=None,
            role="normal",
        )

        assert [(result.email, result.status) for result in results] == [
            ("first@example.com", "failed"),
            ("second@example.com", "success"),
        ]
        assert account_domain.delivery.send.call_args.kwargs["email"] == "second@example.com"
        account_domain.delivery.send.assert_called_once()

    @staticmethod
    def test_bulk_invitation_retains_partial_results_under_workspace_lock(
        account_domain: AccountDomain, members: tuple[str, str, str]
    ) -> None:
        workspace_id, owner_id, _ = members
        account_domain.delivery.acquire.return_value = nullcontext()
        account_domain.delivery.send.side_effect = [None, RuntimeError("Mail unavailable")]

        results = account_domain.invitations.invite_many(
            RequestContext("request", None, owner_id, workspace_id),
            emails=["new@example.com", "member@example.com", "failed@example.com"],
            language=None,
            role="normal",
        )

        assert [(result.email, result.status) for result in results] == [
            ("new@example.com", "success"),
            ("member@example.com", "already_member"),
            ("failed@example.com", "failed"),
        ]
        assert results[-1].message == "Mail unavailable"
        account_domain.delivery.acquire.assert_called_once_with(workspace_id)

    @staticmethod
    @pytest.fixture
    def owner_transfer(account_domain: AccountDomain) -> tuple[WorkspaceOwnerTransferService, Mock]:
        challenges = create_autospec(OwnerTransferGateway, instance=True)
        challenges.is_ip_limited.return_value = False
        challenges.is_verification_limited.return_value = False
        challenges.read_token.return_value = OwnerTransferToken("owner@example.com", "123456")
        challenges.issue_token.return_value = "promoted-token"
        return WorkspaceOwnerTransferService(
            accounts=account_domain.repository,
            workspaces=account_domain.workspaces,
            members=account_domain.members,
            challenges=challenges,
        ), challenges

    @staticmethod
    @pytest.mark.parametrize(("hint", "expected"), [(None, "zh-Hans"), ("ja-JP", "ja-JP")])
    def test_owner_confirmation_uses_requested_locale_or_saved_preference(
        owner_transfer: tuple[WorkspaceOwnerTransferService, Mock],
        members: tuple[str, str, str],
        sqlite_session: Session,
        hint: str | None,
        expected: str,
    ) -> None:
        service, challenges = owner_transfer
        workspace_id, owner_id, _ = members
        owner = sqlite_session.get(Account, owner_id)
        assert owner is not None
        owner.interface_language = "zh-Hans"
        sqlite_session.commit()
        challenges.send_confirmation.return_value = "challenge-token"

        token = service.send_code(
            RequestContext("request", None, owner_id, workspace_id), ip_address="127.0.0.1", language=hint
        )

        assert token == "challenge-token"
        challenges.send_confirmation.assert_called_once()
        assert challenges.send_confirmation.call_args.args[2] == expected

    @staticmethod
    @pytest.mark.parametrize(
        ("challenge", "code", "error"),
        [
            (None, "123456", InvalidOwnerTransferTokenError),
            (OwnerTransferToken("other@example.com", "123456"), "123456", InvalidOwnerTransferEmailError),
            (OwnerTransferToken("owner@example.com", "123456"), "000000", InvalidOwnerTransferCodeError),
        ],
    )
    def test_owner_verification_failure_preserves_challenge(
        owner_transfer: tuple[WorkspaceOwnerTransferService, Mock],
        members: tuple[str, str, str],
        challenge: OwnerTransferToken | None,
        code: str,
        error: type[Exception],
    ) -> None:
        service, challenges = owner_transfer
        workspace_id, owner_id, _ = members
        challenges.read_token.return_value = challenge
        with pytest.raises(error):
            service.verify_code(RequestContext("request", None, owner_id, workspace_id), token="challenge", code=code)
        challenges.revoke_token.assert_not_called()
        challenges.issue_token.assert_not_called()
        if error is InvalidOwnerTransferCodeError:
            challenges.record_verification_failure.assert_called_once_with("owner@example.com")

    @staticmethod
    def test_owner_verification_promotes_token_and_clears_failure_count(
        owner_transfer: tuple[WorkspaceOwnerTransferService, Mock],
        members: tuple[str, str, str],
    ) -> None:
        service, challenges = owner_transfer
        workspace_id, owner_id, _ = members
        result = service.verify_code(
            RequestContext("request", None, owner_id, workspace_id), token="challenge", code="123456"
        )
        assert result == ("owner@example.com", "promoted-token")
        challenges.revoke_token.assert_called_once_with("challenge")
        challenges.reset_verification_failures.assert_called_once_with("owner@example.com")

    @staticmethod
    def test_owner_transfer_commits_roles_before_notification(
        owner_transfer: tuple[WorkspaceOwnerTransferService, Mock],
        members: tuple[str, str, str],
        account_domain: AccountDomain,
    ) -> None:
        service, challenges = owner_transfer
        workspace_id, owner_id, member_id = members

        def notify(*, old_owner: AccountSnapshot, new_owner: AccountSnapshot, workspace_name: str) -> None:
            assert (old_owner.id, new_owner.id, workspace_name) == (owner_id, member_id, "Workspace")
            assert account_domain.members.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.NORMAL
            assert account_domain.members.get_role(workspace_id, member_id) == _member_service_TenantAccountRole.OWNER

        challenges.notify.side_effect = notify
        service.transfer(
            RequestContext("request", None, owner_id, workspace_id), member_id=member_id, token="challenge"
        )
        challenges.notify.assert_called_once()

    @staticmethod
    def test_owner_transfer_rejects_accounts_outside_workspace(
        owner_transfer: tuple[WorkspaceOwnerTransferService, Mock],
        members: tuple[str, str, str],
        account_domain: AccountDomain,
    ) -> None:
        service, challenges = owner_transfer
        workspace_id, owner_id, _ = members
        outside = account_domain.accounts.create_account("outside@example.com", "Outside", "en-US")
        with pytest.raises(MemberNotInTenantError):
            service.transfer(
                RequestContext("request", None, owner_id, workspace_id), member_id=outside.id, token="challenge"
            )
        assert account_domain.members.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER
        challenges.notify.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize("operation", ["send_code", "transfer"])
    def test_owner_transfer_reports_missing_workspace(
        owner_transfer: tuple[WorkspaceOwnerTransferService, Mock],
        members: tuple[str, str, str],
        account_domain: AccountDomain,
        monkeypatch: pytest.MonkeyPatch,
        operation: str,
    ) -> None:
        service, challenges = owner_transfer
        workspace_id, owner_id, member_id = members
        monkeypatch.setattr(account_domain.workspaces, "get", lambda _workspace_id: None)
        context = RequestContext("request", None, owner_id, workspace_id)
        if operation == "send_code":
            with pytest.raises(WorkspaceNotFoundError):
                service.send_code(context, ip_address="127.0.0.1", language=None)
        else:
            with pytest.raises(WorkspaceNotFoundError):
                service.transfer(context, member_id=member_id, token="challenge")
        challenges.send_confirmation.assert_not_called()
        challenges.notify.assert_not_called()
        assert account_domain.members.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER

    @staticmethod
    def test_rbac_transfer_failure_leaves_local_owner_unchanged(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
    ) -> None:
        workspace_id, owner_id, member_id = members
        account_domain.access.rbac_enabled = True
        account_domain.access.is_owner.side_effect = lambda _workspace_id, _actor_id, member_id: member_id == owner_id
        account_domain.access.transfer_owner.side_effect = RuntimeError("RBAC unavailable")
        with pytest.raises(RuntimeError, match="RBAC unavailable"):
            account_domain.members.update_role(workspace_id, member_id, "owner", owner_id)
        assert account_domain.members.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER
        assert account_domain.members.get_role(workspace_id, member_id) == _member_service_TenantAccountRole.NORMAL

    @staticmethod
    @pytest.fixture
    def rbac_access(
        monkeypatch: pytest.MonkeyPatch,
        config_overrides: Callable[..., None],
        members: tuple[str, str, str],
    ) -> tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments]:
        config_overrides(RBAC_ENABLED=True, DATASET_OPERATOR_ENABLED=True)
        gateway = DeploymentWorkspaceMemberAccessGateway(
            invitations=create_autospec(RedisInvitationTokenStore, instance=True)
        )
        roles = [
            RBACRole(
                id=f"role-{tag}", name=tag, type="", category="global_system_default", role_tag=tag, is_builtin=True
            )
            for tag in [*(role.value for role in _member_service_TenantAccountRole), "no_access"]
        ]
        _, owner_id, _ = members
        roles_by_tag = {role.role_tag: role for role in roles}

        def get_roles(tenant_id: str, account_id: str | None, member_account_id: str) -> MemberRolesResponse:
            del tenant_id, account_id
            tag = "owner" if member_account_id == owner_id else "normal"
            return MemberRolesResponse(account_id=member_account_id, roles=[roles_by_tag[tag]])

        monkeypatch.setattr(RBACService.Roles, "list", lambda *_args, **_kwargs: Paginated[RBACRole](data=roles))
        monkeypatch.setattr(RBACService.MemberRoles, "get", get_roles)
        monkeypatch.setattr(gateway, "permission_keys", lambda _workspace_id, _actor_id: {"workspace.role.manage"})
        replace = RecordedRoleAssignments()
        monkeypatch.setattr(RBACService.MemberRoles, "replace", replace)
        return gateway, replace

    @staticmethod
    @pytest.fixture
    def rbac_invitations(
        account_domain: AccountDomain,
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
        monkeypatch: pytest.MonkeyPatch,
    ) -> WorkspaceInvitationService:
        access, _ = rbac_access
        monkeypatch.setattr(access, "permission_keys", lambda _workspace, _actor: {"workspace.member.manage"})
        account_domain.delivery.acquire.return_value = nullcontext()
        return WorkspaceInvitationService(
            accounts=account_domain.accounts,
            workspaces=account_domain.workspaces,
            members=WorkspaceMemberService(
                begin_member_removal=account_domain.begin_member_removal,
                workspaces=account_domain.workspaces,
                accounts=account_domain.repository,
                access=access,
                invitation_links=account_domain.delivery,
            ),
            invitations=account_domain.delivery,
        )

    @staticmethod
    @pytest.mark.parametrize("role", ["normal", "admin"])
    def test_a_single_rbac_invitation_assigns_the_role_that_stands_for_the_named_one(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
        rbac_invitations: WorkspaceInvitationService,
        role: str,
    ) -> None:
        workspace_id, owner_id, _ = members
        _, assigned = rbac_access

        invitation = rbac_invitations.invite(
            RequestContext("request", None, owner_id, workspace_id), "invited@example.com", None, role
        )

        assert invitation.role == role
        assert [(item.member_account_id, item.role_ids) for item in assigned.calls] == [
            (invitation.account_id, [f"role-{role}"])
        ]
        # Accepting the link assigns the role again, from the same id.
        assert account_domain.delivery.create.call_args.args[0].role == f"role-{role}"

    @staticmethod
    def test_an_rbac_role_that_cannot_be_found_leaves_no_member_behind(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        rbac_invitations: WorkspaceInvitationService,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        workspace_id, owner_id, _ = members
        monkeypatch.setattr(RBACService.Roles, "list", lambda *_args, **_kwargs: Paginated[RBACRole](data=[]))

        with pytest.raises(ValueError, match="Builtin RBAC role not found"):
            rbac_invitations.invite(
                RequestContext("request", None, owner_id, workspace_id), "invited@example.com", None, "normal"
            )

        assert account_domain.repository.find_by_email("invited@example.com") is None
        account_domain.delivery.create.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize(
        ("status", "already_joined"),
        [
            (None, False),
            (AccountStatus.PENDING, False),
            (AccountStatus.PENDING, True),
            (AccountStatus.ACTIVE, False),
            (AccountStatus.ACTIVE, True),
            (AccountStatus.UNINITIALIZED, False),
        ],
        ids=[
            "new-account",
            "pending-account",
            "pending-member",
            "active-account",
            "active-member",
            "uninitialized-account",
        ],
    )
    def test_rbac_invitation_assigns_requested_role(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        sqlite_session: Session,
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
        monkeypatch: pytest.MonkeyPatch,
        status: AccountStatus | None,
        already_joined: bool,
    ) -> None:
        from tasks.initialize_created_app_rbac_access_task import sync_joined_workspace_member_rbac_access_task

        workspace_id, owner_id, _ = members
        email = "invited@example.com"
        if status is not None:
            account = Account(name="Invited", email=email, status=status)
            sqlite_session.add(account)
            if already_joined:
                sqlite_session.add(
                    TenantAccountJoin(
                        tenant_id=workspace_id, account_id=account.id, role=_member_service_TenantAccountRole.NORMAL
                    )
                )
            sqlite_session.commit()
        access, replace = rbac_access
        monkeypatch.setattr(access, "permission_keys", lambda _workspace, _actor: {"workspace.member.manage"})
        synced_members: list[tuple[str, str, str | None]] = []

        def sync(tenant_id: str, member_account_id: str, operator_account_id: str | None = None) -> None:
            synced_members.append((tenant_id, member_account_id, operator_account_id))

        monkeypatch.setattr(sync_joined_workspace_member_rbac_access_task, "delay", sync)
        member_service = WorkspaceMemberService(
            begin_member_removal=account_domain.begin_member_removal,
            workspaces=account_domain.workspaces,
            accounts=account_domain.repository,
            access=access,
            invitation_links=account_domain.delivery,
        )
        invitations = WorkspaceInvitationService(
            accounts=account_domain.accounts,
            workspaces=account_domain.workspaces,
            members=member_service,
            invitations=account_domain.delivery,
        )
        account_domain.delivery.acquire.return_value = nullcontext()

        results = invitations.invite_many(
            RequestContext("request", None, owner_id, workspace_id),
            emails=[email],
            language="en-US",
            role="custom-role-id",
        )

        invited = account_domain.repository.find_by_email(email)
        assert invited is not None
        assert member_service.get_role(workspace_id, invited.id) == _member_service_TenantAccountRole.NORMAL
        if already_joined:
            assert replace.calls == []
        else:
            assignments = [item for item in replace.calls if item.tenant_id == workspace_id]
            assert len(assignments) == 1
            assert assignments[0].account_id == owner_id
            assert assignments[0].member_account_id == invited.id
            assert assignments[0].role_ids == ["custom-role-id"]
            assert len(replace.calls) == 1
        if status in {AccountStatus.ACTIVE, AccountStatus.UNINITIALIZED}:
            assert results[0].status == "already_member"
            assert invited.status == AccountStatus.ACTIVE.value
            account_domain.delivery.create.assert_not_called()
            account_domain.delivery.send.assert_not_called()
            if status == AccountStatus.UNINITIALIZED:
                sqlite_session.expire_all()
                persisted = sqlite_session.get(Account, invited.id)
                assert persisted is not None
                assert persisted.initialized_at is not None
        else:
            assert results[0].status == "success"
            assert invited.status == "pending"
            invitation = account_domain.delivery.create.call_args.args[0]
            assert invitation.account_id == invited.id
            assert invitation.role == "custom-role-id"
            assert invitation.requires_setup is True
            account_domain.delivery.send.assert_called_once_with(
                language="en-US",
                email=email,
                token="invitation-token",
                inviter_name="Owner",
                workspace_name="Workspace",
            )
        assert synced_members == (
            [(workspace_id, invited.id, owner_id)]
            if status in {AccountStatus.ACTIVE, AccountStatus.UNINITIALIZED} and not already_joined
            else []
        )

    @staticmethod
    @pytest.mark.parametrize(
        "operator_role",
        [
            _member_service_TenantAccountRole.NORMAL,
            _member_service_TenantAccountRole.EDITOR,
            _member_service_TenantAccountRole.ADMIN,
            _member_service_TenantAccountRole.DATASET_OPERATOR,
        ],
    )
    @pytest.mark.parametrize(
        "new_role",
        [
            _member_service_TenantAccountRole.NORMAL,
            _member_service_TenantAccountRole.EDITOR,
            _member_service_TenantAccountRole.ADMIN,
            _member_service_TenantAccountRole.DATASET_OPERATOR,
        ],
    )
    def test_rbac_role_managers_cannot_demote_owner(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        sqlite_session: Session,
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
        operator_role: _member_service_TenantAccountRole,
        new_role: _member_service_TenantAccountRole,
    ) -> None:
        workspace_id, owner_id, operator_id = members
        membership = sqlite_session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == operator_id))
        assert membership is not None
        membership.role = operator_role
        sqlite_session.commit()
        gateway, replace = rbac_access
        service = WorkspaceMemberService(
            begin_member_removal=account_domain.begin_member_removal,
            workspaces=account_domain.workspaces,
            accounts=account_domain.repository,
            access=gateway,
            invitation_links=account_domain.delivery,
        )

        with pytest.raises(NoPermissionError):
            service.update_role(workspace_id, owner_id, new_role.value, operator_id)

        assert replace.calls == []
        assert service.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER
        assert service.get_role(workspace_id, operator_id) == operator_role

    @staticmethod
    @pytest.mark.parametrize(
        "operator_role",
        [
            _member_service_TenantAccountRole.NORMAL,
            _member_service_TenantAccountRole.EDITOR,
            _member_service_TenantAccountRole.ADMIN,
            _member_service_TenantAccountRole.DATASET_OPERATOR,
        ],
    )
    def test_rbac_role_managers_cannot_transfer_ownership(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        sqlite_session: Session,
        operator_role: _member_service_TenantAccountRole,
    ) -> None:
        workspace_id, owner_id, operator_id = members
        membership = sqlite_session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == operator_id))
        assert membership is not None
        membership.role = operator_role
        target = Account(name="Target", email="target@example.com")
        sqlite_session.add_all(
            [
                target,
                TenantAccountJoin(
                    tenant_id=workspace_id, account_id=target.id, role=_member_service_TenantAccountRole.NORMAL
                ),
            ]
        )
        sqlite_session.commit()
        account_domain.access.rbac_enabled = True
        account_domain.access.permission_keys.return_value = {"workspace.role.manage"}

        with pytest.raises(NoPermissionError):
            account_domain.members.update_role(workspace_id, target.id, "owner", operator_id)

        account_domain.access.transfer_owner.assert_not_called()
        account_domain.access.change_role.assert_not_called()
        assert account_domain.members.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER
        assert account_domain.members.get_role(workspace_id, target.id) == _member_service_TenantAccountRole.NORMAL

    @staticmethod
    def test_rbac_normal_role_manager_can_update_another_non_owner(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        sqlite_session: Session,
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
    ) -> None:
        workspace_id, owner_id, operator_id = members
        target = Account(name="Target", email="target@example.com")
        sqlite_session.add_all(
            [
                target,
                TenantAccountJoin(
                    tenant_id=workspace_id, account_id=target.id, role=_member_service_TenantAccountRole.NORMAL
                ),
            ]
        )
        sqlite_session.commit()
        gateway, replace = rbac_access
        service = WorkspaceMemberService(
            begin_member_removal=account_domain.begin_member_removal,
            workspaces=account_domain.workspaces,
            accounts=account_domain.repository,
            access=gateway,
            invitation_links=account_domain.delivery,
        )

        service.update_role(workspace_id, target.id, "editor", operator_id)

        assert len(replace.calls) == 1
        assert replace.calls[0].member_account_id == target.id
        assert replace.calls[0].role_ids == ["role-editor"]
        assert service.get_role(workspace_id, target.id) == _member_service_TenantAccountRole.EDITOR
        assert service.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER

    @staticmethod
    @pytest.mark.parametrize(
        "role",
        [
            _member_service_TenantAccountRole.ADMIN,
            _member_service_TenantAccountRole.EDITOR,
            _member_service_TenantAccountRole.NORMAL,
            _member_service_TenantAccountRole.DATASET_OPERATOR,
        ],
    )
    @pytest.mark.parametrize("remote_fails", [False, True])
    def test_rbac_role_update_assigns_requested_role_and_synchronizes_membership(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        sqlite_session: Session,
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
        role: _member_service_TenantAccountRole,
        remote_fails: bool,
    ) -> None:
        workspace_id, owner_id, member_id = members
        previous = (
            _member_service_TenantAccountRole.EDITOR
            if role == _member_service_TenantAccountRole.NORMAL
            else _member_service_TenantAccountRole.NORMAL
        )
        membership = sqlite_session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == member_id))
        assert membership is not None
        membership.role = previous
        sqlite_session.commit()
        gateway, replace = rbac_access
        service = WorkspaceMemberService(
            begin_member_removal=account_domain.begin_member_removal,
            workspaces=account_domain.workspaces,
            accounts=account_domain.repository,
            access=gateway,
            invitation_links=account_domain.delivery,
        )
        if remote_fails:
            replace.failure = RuntimeError("RBAC unavailable")
            with pytest.raises(RuntimeError, match="RBAC unavailable"):
                service.update_role(workspace_id, member_id, role.value, owner_id)
        else:
            service.update_role(workspace_id, member_id, role.value, owner_id)

        assert len(replace.calls) == 1
        assert replace.calls[0].role_ids == [f"role-{role.value}"]
        assert replace.calls[0].member_account_id == member_id
        assert service.get_role(workspace_id, member_id) == (previous if remote_fails else role)
        assert service.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER

    @staticmethod
    def test_rbac_owner_transfer_preserves_other_roles_and_updates_both_memberships(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        workspace_id, owner_id, member_id = members
        gateway, replace = rbac_access
        monkeypatch.setattr(gateway, "owner_id", lambda _workspace_id, _actor_id: owner_id)
        current_roles = MemberRolesResponse(
            account_id=owner_id,
            roles=[
                RBACRole(
                    id="role-owner",
                    name="Owner",
                    type="",
                    category="global_system_default",
                    role_tag="owner",
                    is_builtin=True,
                ),
                RBACRole(id="custom", name="Custom", type=""),
            ],
        )

        def get_roles(tenant_id: str, account_id: str | None, member_account_id: str) -> MemberRolesResponse:
            del tenant_id, account_id
            return current_roles if member_account_id == owner_id else MemberRolesResponse(account_id=member_account_id)

        monkeypatch.setattr(RBACService.MemberRoles, "get", get_roles)
        service = WorkspaceMemberService(
            begin_member_removal=account_domain.begin_member_removal,
            workspaces=account_domain.workspaces,
            accounts=account_domain.repository,
            access=gateway,
            invitation_links=account_domain.delivery,
        )

        service.update_role(workspace_id, member_id, "owner", owner_id)

        assert [(call.member_account_id, call.role_ids) for call in replace.calls] == [
            (owner_id, ["custom"]),
            (member_id, ["role-owner"]),
        ]
        assert service.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.NORMAL
        assert service.get_role(workspace_id, member_id) == _member_service_TenantAccountRole.OWNER

    @staticmethod
    @pytest.mark.parametrize("operation", ["demote_new_owner", "transfer_to_another_member"])
    def test_rbac_owner_is_protected_after_local_transfer_commit_fails(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
        monkeypatch: pytest.MonkeyPatch,
        operation: str,
    ) -> None:
        workspace_id, old_owner_id, new_owner_id = members
        third_member = Account(name="Third", email="third@example.com")
        sqlite_session.add_all(
            [
                third_member,
                TenantAccountJoin(
                    tenant_id=workspace_id, account_id=third_member.id, role=_member_service_TenantAccountRole.NORMAL
                ),
            ]
        )
        sqlite_session.commit()
        gateway, replace = rbac_access
        owner_role = RBACRole(
            id="role-owner", name="Owner", type="", category="global_system_default", role_tag="owner", is_builtin=True
        )
        custom_role = RBACRole(id="custom-manager", name="Role manager", type="")
        remote_roles = {old_owner_id: [owner_role, custom_role], new_owner_id: [], third_member.id: []}
        roles_by_id = {role.id: role for role in [owner_role, custom_role]}

        def get_roles(tenant_id: str, account_id: str | None, member_account_id: str) -> MemberRolesResponse:
            del tenant_id, account_id
            return MemberRolesResponse(account_id=member_account_id, roles=remote_roles[member_account_id])

        def replace_roles(*, tenant_id: str, account_id: str, member_account_id: str, role_ids: list[str]) -> None:
            del tenant_id, account_id
            remote_roles[member_account_id] = [
                roles_by_id.get(role_id, RBACRole(id=role_id, name=role_id, type="")) for role_id in role_ids
            ]

        def fail_commit(session: Session) -> None:
            session.flush()
            raise RuntimeError("Membership commit failed")

        monkeypatch.setattr(RBACService.MemberRoles, "get", get_roles)
        monkeypatch.setattr(
            gateway,
            "owner_id",
            lambda _workspace_id, _actor_id: next(
                member_id for member_id, roles in remote_roles.items() if owner_role in roles
            ),
        )
        replace.on_apply = replace_roles
        service = WorkspaceMemberService(
            begin_member_removal=account_domain.begin_member_removal,
            workspaces=account_domain.workspaces,
            accounts=account_domain.repository,
            access=gateway,
            invitation_links=account_domain.delivery,
        )

        event.listen(sqlite_session_factory, "before_commit", fail_commit)
        try:
            with pytest.raises(RuntimeError, match="Membership commit failed"):
                service.update_role(workspace_id, new_owner_id, "owner", old_owner_id)
        finally:
            event.remove(sqlite_session_factory, "before_commit", fail_commit)

        assert remote_roles[old_owner_id] == [custom_role]
        assert remote_roles[new_owner_id] == [owner_role]
        assert service.get_role(workspace_id, old_owner_id) == _member_service_TenantAccountRole.OWNER
        assert service.get_role(workspace_id, new_owner_id) == _member_service_TenantAccountRole.NORMAL
        replace.calls.clear()

        target_id, role = (new_owner_id, "editor") if operation == "demote_new_owner" else (third_member.id, "owner")
        with pytest.raises(NoPermissionError):
            service.update_role(workspace_id, target_id, role, old_owner_id)

        assert replace.calls == []
        assert remote_roles[old_owner_id] == [custom_role]
        assert remote_roles[new_owner_id] == [owner_role]
        assert remote_roles[third_member.id] == []
        assert service.get_role(workspace_id, old_owner_id) == _member_service_TenantAccountRole.OWNER
        assert service.get_role(workspace_id, new_owner_id) == _member_service_TenantAccountRole.NORMAL
        assert service.get_role(workspace_id, third_member.id) == _member_service_TenantAccountRole.NORMAL

    @staticmethod
    @pytest.mark.parametrize("new_role", ["editor", "owner"])
    def test_rbac_owner_lookup_failure_prevents_role_changes(
        account_domain: AccountDomain,
        members: tuple[str, str, str],
        rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
        monkeypatch: pytest.MonkeyPatch,
        new_role: str,
    ) -> None:
        workspace_id, owner_id, member_id = members
        gateway, replace = rbac_access

        def get_roles(tenant_id: str, account_id: str | None, member_account_id: str) -> MemberRolesResponse:
            del tenant_id, account_id
            if new_role == "editor" or member_account_id == owner_id:
                raise RuntimeError("RBAC unavailable")
            return MemberRolesResponse(account_id=member_account_id)

        monkeypatch.setattr(RBACService.MemberRoles, "get", get_roles)
        service = WorkspaceMemberService(
            begin_member_removal=account_domain.begin_member_removal,
            workspaces=account_domain.workspaces,
            accounts=account_domain.repository,
            access=gateway,
            invitation_links=account_domain.delivery,
        )

        with pytest.raises(RuntimeError, match="RBAC unavailable"):
            service.update_role(workspace_id, member_id, new_role, owner_id)

        assert replace.calls == []
        assert service.get_role(workspace_id, owner_id) == _member_service_TenantAccountRole.OWNER
        assert service.get_role(workspace_id, member_id) == _member_service_TenantAccountRole.NORMAL


def make_context() -> RequestContext:
    return RequestContext(
        request_id="request-1",
        trace_id="trace-1",
        account_id="actor-1",
        active_workspace_id="workspace-1",
    )


def make_member(
    member_id: str,
    *,
    status: str = "active",
    legacy_role: str = "normal",
) -> WorkspaceMemberRecord:
    created_at = datetime(2026, 1, 1)
    return WorkspaceMemberRecord(
        id=member_id,
        name=f"Member {member_id}",
        email=f"{member_id}@example.com",
        avatar=None,
        last_login_at=None,
        last_active_at=created_at,
        created_at=created_at,
        status=status,
        legacy_role=legacy_role,
    )


class RecordingMemberQuery:
    def __init__(self, records: Sequence[WorkspaceMemberRecord]) -> None:
        self.records = tuple(records)
        self.workspace_ids: list[str] = []
        self.requested_roles: list[_workspace_member_query_service_TenantAccountRole | None] = []

    def list_for_workspace(
        self, workspace_id: str, *, role: _workspace_member_query_service_TenantAccountRole | None = None
    ) -> Sequence[WorkspaceMemberRecord]:
        self.workspace_ids.append(workspace_id)
        self.requested_roles.append(role)
        return self.records

    def member_page(self, workspace_id: str, *, page: int, limit: int, keyword: str) -> WorkspaceMemberPage:
        raise AssertionError(f"Unexpected paginated member query: {workspace_id=}, {page=}, {limit=}, {keyword=}")


class RecordingRoleResolver:
    def __init__(self, roles: Mapping[str, Sequence[WorkspaceMemberRole]]) -> None:
        self.roles = roles
        self.calls: list[tuple[str, str, tuple[WorkspaceMemberRoleSubject, ...]]] = []
        self.languages: list[str | None] = []

    def resolve_many(
        self,
        workspace_id: str,
        actor_account_id: str,
        subjects: Sequence[WorkspaceMemberRoleSubject],
        *,
        language: str | None = None,
    ) -> Mapping[str, Sequence[WorkspaceMemberRole]]:
        self.calls.append((workspace_id, actor_account_id, tuple(subjects)))
        self.languages.append(language)
        return self.roles


class FailingRoleResolver:
    def resolve_many(
        self,
        workspace_id: str,
        actor_account_id: str,
        subjects: Sequence[WorkspaceMemberRoleSubject],
        *,
        language: str | None = None,
    ) -> Mapping[str, Sequence[WorkspaceMemberRole]]:
        del workspace_id, actor_account_id, subjects, language
        raise RoleResolutionError


class RoleResolutionError(Exception):
    pass


class TestWorkspaceMemberQueryServiceCases:
    @staticmethod
    @pytest.mark.parametrize("language", [None, "ja"])
    def test_list_current_projects_members_and_merges_roles_by_account_id(language: str | None) -> None:
        active = make_member("active", legacy_role="owner")
        pending = make_member("pending", status="pending")
        members = RecordingMemberQuery([active, pending])
        roles = RecordingRoleResolver(
            {
                active.id: [
                    WorkspaceMemberRole(id="workspace.owner", name="Owner"),
                    WorkspaceMemberRole(id="workspace.editor", name="Editor"),
                ]
            }
        )
        service = WorkspaceMemberQueryService(members=members, roles=roles)

        result = service.list_current(make_context(), language=language)

        by_id = {member.id: member for member in result}
        assert set(by_id) == {"active", "pending"}
        assert by_id["active"] == WorkspaceMemberSummary(
            id=active.id,
            name=active.name,
            email=active.email,
            avatar=active.avatar,
            last_login_at=active.last_login_at,
            last_active_at=active.last_active_at,
            created_at=active.created_at,
            role=active.legacy_role,
            roles=(
                WorkspaceMemberRole(id="workspace.owner", name="Owner"),
                WorkspaceMemberRole(id="workspace.editor", name="Editor"),
            ),
            status=active.status,
        )
        assert by_id["pending"].status == "pending"
        assert by_id["pending"].roles == ()
        assert members.workspace_ids == ["workspace-1"]
        assert roles.languages == [language]
        assert roles.calls == [
            (
                "workspace-1",
                "actor-1",
                (
                    WorkspaceMemberRoleSubject(account_id=active.id, legacy_role=active.legacy_role),
                    WorkspaceMemberRoleSubject(account_id=pending.id, legacy_role=pending.legacy_role),
                ),
            )
        ]

    @staticmethod
    def test_list_current_propagates_role_resolution_failure() -> None:
        members = RecordingMemberQuery([make_member("member-1")])
        service = WorkspaceMemberQueryService(members=members, roles=FailingRoleResolver())

        with pytest.raises(RoleResolutionError):
            service.list_current(make_context())

    @staticmethod
    @pytest.mark.parametrize("operators_only", [True, False])
    def test_member_listing_passes_role_filter_to_repository(operators_only: bool) -> None:
        records = [make_member("operator", legacy_role="dataset_operator")]
        members = RecordingMemberQuery(records)
        roles = RecordingRoleResolver({})
        service = WorkspaceMemberQueryService(members=members, roles=roles)

        assert service.list_members("workspace-1", dataset_operators_only=operators_only) == tuple(records)
        assert members.workspace_ids == ["workspace-1"]
        assert members.requested_roles == [
            _workspace_member_query_service_TenantAccountRole.DATASET_OPERATOR if operators_only else None
        ]
        assert roles.calls == []

    @staticmethod
    @pytest.mark.parametrize(
        ("count", "page", "limit", "expected_ids"),
        [(5, 2, 2, ["2", "3"]), (5, 3, 2, ["4"]), (5, 4, 2, []), (0, 1, 20, [])],
    )
    def test_member_page_preserves_total_and_order(count: int, page: int, limit: int, expected_ids: list[str]) -> None:
        members = RecordingMemberQuery([make_member(str(index)) for index in range(count)])
        roles = RecordingRoleResolver({})
        service = WorkspaceMemberQueryService(members=members, roles=roles)

        result = service.list_page(make_context(), page=page, limit=limit)

        assert result.total == count
        assert [member.id for member in result.members] == expected_ids
        assert members.workspace_ids == ["workspace-1"]
        assert roles.calls == []


@pytest.mark.parametrize("existing_member", [True, False])
def test_membership_write_does_not_provision_missing_contact_identity(
    account_domain: AccountDomain,
    members_without_contact: tuple[str, str, str],
    sqlite_session: Session,
    existing_member: bool,
) -> None:
    workspace_id, _, member_id = members_without_contact
    if not existing_member:
        membership = sqlite_session.scalars(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == workspace_id,
                TenantAccountJoin.account_id == member_id,
            )
        ).one()
        sqlite_session.delete(membership)
        sqlite_session.commit()

    account_domain.workspaces.upsert_member(
        workspace_id=workspace_id, account_id=member_id, role=TenantAccountRole.EDITOR
    )
    assert account_domain.members.get_role(workspace_id, member_id) == TenantAccountRole.EDITOR
    assert (
        sqlite_session.scalar(
            select(HumanInputContactIdentity.id).where(HumanInputContactIdentity.account_id == member_id)
        )
        is None
    )


@pytest.fixture
def members(account_domain: AccountDomain, sqlite_session: Session) -> tuple[str, str, str]:
    owner = account_domain.accounts.create_account("owner@example.com", "Owner", "en-US")
    member = account_domain.accounts.create_account("member@example.com", "Member", "en-US")
    tenant = Tenant(name="Workspace")
    sqlite_session.add_all(
        [
            tenant,
            TenantAccountJoin(
                account_id=owner.id, tenant_id=tenant.id, role=_member_service_TenantAccountRole.OWNER, current=True
            ),
            TenantAccountJoin(account_id=member.id, tenant_id=tenant.id, role=_member_service_TenantAccountRole.NORMAL),
        ]
    )
    sqlite_session.commit()
    return tenant.id, owner.id, member.id


@pytest.fixture
def members_without_contact(sqlite_session: Session, members: tuple[str, str, str]) -> tuple[str, str, str]:
    _, _, member_id = members
    identity = sqlite_session.scalars(
        select(HumanInputContactIdentity).where(HumanInputContactIdentity.account_id == member_id)
    ).one()
    sqlite_session.delete(identity)
    sqlite_session.commit()
    return members


@pytest.mark.parametrize(
    ("status", "other_workspace", "deleted"),
    [("pending", False, False), ("pending", True, False), ("active", False, False)],
)
def test_removal_retains_invitee_accounts(
    account_domain: AccountDomain,
    sqlite_session: Session,
    members: tuple[str, str, str],
    status: str,
    other_workspace: bool,
    deleted: bool,
) -> None:
    workspace_id, owner_id, member_id = members
    member = sqlite_session.get(Account, member_id)
    assert member is not None
    member.status = AccountStatus(status)
    if other_workspace:
        tenant = Tenant(name="Other")
        sqlite_session.add_all(
            [tenant, TenantAccountJoin(account_id=member_id, tenant_id=tenant.id, role=TenantAccountRole.NORMAL)]
        )
    sqlite_session.commit()
    sqlite_session.expunge_all()
    account_domain.members.remove(workspace_id, member_id, owner_id)
    assert (sqlite_session.get(Account, member_id) is None) == deleted
    assert account_domain.members.get_role(workspace_id, member_id) is None
    account_domain.access.revoke_pending_invitations.assert_called_once_with(workspace_id, member_id)
    account_domain.access.member_removed.assert_called_once()
    assert account_domain.access.member_removed.call_args.args[1].account_deleted == deleted


def test_removal_retry_replays_external_cleanup_without_revoking_again(
    account_domain: AccountDomain,
    members: tuple[str, str, str],
    sqlite_session: Session,
    config_overrides: Callable[..., None],
) -> None:
    workspace_id, owner_id, member_id = members
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    revoked = False
    admission_held = False
    finalization_attempts = 0

    @contextmanager
    def acquire_admission(_workspace_id: str) -> Generator[object]:
        nonlocal admission_held
        assert not admission_held
        admission_held = True
        try:
            yield object()
        finally:
            admission_held = False

    def revoke_pending_invitations(_workspace_id: str, _account_id: str) -> None:
        nonlocal revoked
        assert admission_held
        revoked = True

    def member_removed(_workspace_id: str, _removal: WorkspaceMemberRemoval) -> None:
        nonlocal finalization_attempts
        assert admission_held
        finalization_attempts += 1
        if finalization_attempts == 1:
            raise RuntimeError("billing unavailable")

    account_domain.delivery.acquire.side_effect = acquire_admission
    account_domain.access.revoke_pending_invitations.side_effect = revoke_pending_invitations
    account_domain.access.can_replay_member_removal.side_effect = lambda *_args: admission_held and revoked
    account_domain.access.member_removed.side_effect = member_removed

    with pytest.raises(RuntimeError, match="billing unavailable"):
        account_domain.members.remove(workspace_id, member_id, owner_id, keep_as_platform_contact=True)
    account_domain.members.remove(workspace_id, member_id, owner_id)

    account_domain.access.revoke_pending_invitations.assert_called_once_with(workspace_id, member_id)
    assert account_domain.access.member_removed.call_count == 2
    assert account_domain.members.get_role(workspace_id, member_id) is None
    contact = SQLAlchemyContactRepository(sqlite_session).get_contact_by_account_id(
        TenantId(workspace_id), AccountId(member_id)
    )
    assert contact is not None
    assert contact.type is ContactType.PLATFORM


def test_removal_retry_does_not_revoke_or_clean_up_after_a_new_invitation(
    account_domain: AccountDomain, members: tuple[str, str, str]
) -> None:
    workspace_id, owner_id, member_id = members
    subject_revoked = False

    def revoke_pending_invitations(_workspace_id: str, _account_id: str) -> None:
        nonlocal subject_revoked
        subject_revoked = True

    account_domain.access.revoke_pending_invitations.side_effect = revoke_pending_invitations
    account_domain.access.can_replay_member_removal.side_effect = lambda *_args: subject_revoked
    account_domain.access.member_removed.side_effect = RuntimeError("RBAC unavailable")

    with pytest.raises(RuntimeError, match="RBAC unavailable"):
        account_domain.members.remove(workspace_id, member_id, owner_id)
    subject_revoked = False  # A later invitation starts a new subject lifecycle.

    with pytest.raises(MemberNotInTenantError):
        account_domain.members.remove(workspace_id, member_id, owner_id)

    account_domain.access.revoke_pending_invitations.assert_called_once_with(workspace_id, member_id)
    account_domain.access.member_removed.assert_called_once()


def test_removal_retry_replays_cleanup_after_the_pending_account_was_deleted(
    account_domain: AccountDomain,
    sqlite_session: Session,
    members: tuple[str, str, str],
) -> None:
    workspace_id, owner_id, member_id = members
    member = sqlite_session.get(Account, member_id)
    assert member is not None
    member.status = AccountStatus.PENDING
    sqlite_session.commit()
    revoked = False
    finalizations: list[WorkspaceMemberRemoval] = []

    def revoke_pending_invitations(_workspace_id: str, _account_id: str) -> None:
        nonlocal revoked
        revoked = True

    def member_removed(_workspace_id: str, removal: WorkspaceMemberRemoval) -> None:
        finalizations.append(removal)
        if len(finalizations) == 1:
            raise RuntimeError("enterprise unavailable")

    account_domain.access.revoke_pending_invitations.side_effect = revoke_pending_invitations
    account_domain.access.can_replay_member_removal.side_effect = lambda *_args: revoked
    account_domain.access.member_removed.side_effect = member_removed

    with pytest.raises(RuntimeError, match="enterprise unavailable"):
        account_domain.members.remove(workspace_id, member_id, owner_id)
    sqlite_session.expire_all()
    # A separate account deletion can complete before the cleanup retry.
    invitee = sqlite_session.get_one(Account, member_id)
    sqlite_session.delete(invitee)
    sqlite_session.commit()

    account_domain.members.remove(workspace_id, member_id, owner_id)

    assert len(finalizations) == 2
    assert finalizations[1] == WorkspaceMemberRemoval(account_id=member_id, email="", account_deleted=True)
    account_domain.access.revoke_pending_invitations.assert_called_once_with(workspace_id, member_id)


def test_new_invitation_normalizes_email_and_defers_membership_until_acceptance(
    account_domain: AccountDomain, members: tuple[str, str, str], sqlite_session: Session
) -> None:
    workspace_id, owner_id, _ = members
    result = account_domain.invitations.invite(
        RequestContext("request", None, owner_id, workspace_id), "New@Example.com", "en-US", "editor"
    )
    assert result.token == "invitation-token"
    assert result.email == "new@example.com"
    assert result.workspace_id == workspace_id
    assert result.role == "editor"
    account_domain.delivery.acquire.assert_called_once_with(workspace_id)
    invitee = account_domain.repository.find_by_email("new@example.com")
    assert invitee is not None
    assert result.account_id == invitee.id
    assert invitee.status == "pending"
    assert account_domain.members.get_role(workspace_id, invitee.id) is None
    membership = account_domain.workspaces.find_membership(invitee.id, workspace_id)
    assert membership is None
    invitation = account_domain.delivery.create.call_args.args[0]
    assert invitation.requires_setup is True
    assert invitation.email == "new@example.com"
    assert list(sqlite_session.scalars(select(Tenant.id))) == [workspace_id]


def test_bulk_invitation_deduplicates_equivalent_normalized_emails(
    account_domain: AccountDomain, members: tuple[str, str, str]
) -> None:
    workspace_id, owner_id, _ = members

    results = account_domain.invitations.invite_many(
        RequestContext("request", None, owner_id, workspace_id),
        emails=["User.Name+first@Gmail.com", "username@gmail.com"],
        language="en-US",
        role="normal",
    )

    assert [(result.email, result.status) for result in results] == [("user.name+first@gmail.com", "success")]
    account_domain.delivery.create.assert_called_once()
    account_domain.delivery.send.assert_called_once()


def test_rbac_authorized_normal_member_can_remove_another_member(
    account_domain: AccountDomain,
    members: tuple[str, str, str],
    sqlite_session: Session,
) -> None:
    workspace_id, _, member_id = members
    operator = Account(name="RBAC manager", email="rbac-manager@example.com")
    sqlite_session.add_all(
        [
            operator,
            TenantAccountJoin(
                account_id=operator.id,
                tenant_id=workspace_id,
                role=TenantAccountRole.NORMAL,
            ),
        ]
    )
    sqlite_session.commit()

    account_domain.access.rbac_enabled = True
    account_domain.access.permission_keys.return_value = {"workspace.member.manage"}
    account_domain.access.is_owner.return_value = False

    account_domain.members.remove(workspace_id, member_id, operator.id)

    assert account_domain.members.get_role(workspace_id, member_id) is None


@pytest.fixture
def owner_transfer(account_domain: AccountDomain) -> tuple[WorkspaceOwnerTransferService, Mock]:
    challenges = create_autospec(OwnerTransferGateway, instance=True)
    challenges.is_ip_limited.return_value = False
    challenges.is_verification_limited.return_value = False
    challenges.read_token.return_value = OwnerTransferToken("owner@example.com", "123456")
    challenges.issue_token.return_value = "promoted-token"
    return WorkspaceOwnerTransferService(
        accounts=account_domain.repository,
        workspaces=account_domain.workspaces,
        members=account_domain.members,
        challenges=challenges,
    ), challenges


@pytest.fixture
def rbac_access(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    members: tuple[str, str, str],
) -> tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments]:
    config_overrides(RBAC_ENABLED=True, DATASET_OPERATOR_ENABLED=True)
    gateway = DeploymentWorkspaceMemberAccessGateway(
        invitations=create_autospec(RedisInvitationTokenStore, instance=True)
    )
    roles = [
        RBACRole(id=f"role-{tag}", name=tag, type="", category="global_system_default", role_tag=tag, is_builtin=True)
        for tag in [*(role.value for role in TenantAccountRole), "no_access"]
    ]
    _, owner_id, _ = members
    roles_by_tag = {role.role_tag: role for role in roles}

    def get_roles(tenant_id: str, account_id: str | None, member_account_id: str) -> MemberRolesResponse:
        del tenant_id, account_id
        tag = "owner" if member_account_id == owner_id else "normal"
        return MemberRolesResponse(account_id=member_account_id, roles=[roles_by_tag[tag]])

    monkeypatch.setattr(RBACService.Roles, "list", lambda *_args, **_kwargs: Paginated[RBACRole](data=roles))
    monkeypatch.setattr(RBACService.MemberRoles, "get", get_roles)
    monkeypatch.setattr(gateway, "permission_keys", lambda _workspace_id, _actor_id: {"workspace.role.manage"})
    replace = RecordedRoleAssignments()
    monkeypatch.setattr(RBACService.MemberRoles, "replace", replace)
    return gateway, replace


def test_member_removal_attempts_every_external_finalizer_after_a_failure(
    rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    access, _ = rbac_access
    attempts: list[str] = []

    def invalidate_billing(_workspace_id: str) -> None:
        attempts.append("billing")
        raise RuntimeError("billing unavailable")

    def sync_enterprise(**_kwargs: object) -> bool:
        attempts.append("enterprise")
        raise RuntimeError("enterprise unavailable")

    def delete_rbac_bindings(*, tenant_id: str, account_id: str) -> None:
        assert (tenant_id, account_id) == ("workspace-1", "account-1")
        attempts.append("rbac")

    monkeypatch.setattr(gateways.BillingService, "clean_billing_info_cache", invalidate_billing)
    monkeypatch.setattr(account_deletion_sync, "sync_workspace_member_removal", sync_enterprise)
    monkeypatch.setattr(RBACService.MemberRoles, "delete_rbac_bindings", delete_rbac_bindings)

    with pytest.raises(RuntimeError, match="billing unavailable"):
        access.member_removed(
            "workspace-1",
            WorkspaceMemberRemoval(account_id="account-1", email="member@example.com", account_deleted=False),
        )

    assert attempts == ["billing", "enterprise", "rbac"]


def test_enterprise_false_result_is_replayed_after_committed_member_removal(
    account_domain: AccountDomain,
    members: tuple[str, str, str],
    rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    workspace_id, owner_id, member_id = members
    access, _ = rbac_access
    invitations = access._invitations
    revocations: list[tuple[str, str]] = []
    monkeypatch.setattr(invitations, "acquire_workspace_admission", lambda _workspace_id: nullcontext(object()))
    monkeypatch.setattr(invitations, "is_subject_revoked", lambda _workspace_id, _account_id: True)
    monkeypatch.setattr(
        invitations,
        "revoke_subject",
        lambda revoked_workspace_id, revoked_account_id: revocations.append((revoked_workspace_id, revoked_account_id)),
    )
    monkeypatch.setattr(access, "permission_keys", lambda _workspace_id, _actor_id: {"workspace.member.manage"})
    sync_results = iter((False, True))
    sync_attempts: list[str] = []
    rbac_deletions: list[tuple[str, str]] = []

    def sync_enterprise(*, workspace_id: str, member_id: str, source: str) -> bool:
        assert source == "workspace_member_removed"
        sync_attempts.append(f"{workspace_id}:{member_id}")
        return next(sync_results)

    def delete_rbac_bindings(*, tenant_id: str, account_id: str) -> None:
        rbac_deletions.append((tenant_id, account_id))

    monkeypatch.setattr(account_deletion_sync, "sync_workspace_member_removal", sync_enterprise)
    monkeypatch.setattr(RBACService.MemberRoles, "delete_rbac_bindings", delete_rbac_bindings)
    service = WorkspaceMemberService(
        begin_member_removal=account_domain.begin_member_removal,
        workspaces=account_domain.workspaces,
        accounts=account_domain.repository,
        access=access,
        invitation_links=account_domain.delivery,
    )

    with pytest.raises(RuntimeError, match="Enterprise workspace member removal sync did not complete"):
        service.remove(workspace_id, member_id, owner_id)
    service.remove(workspace_id, member_id, owner_id)

    assert revocations == [(workspace_id, member_id)]
    assert sync_attempts == [f"{workspace_id}:{member_id}", f"{workspace_id}:{member_id}"]
    assert rbac_deletions == [(workspace_id, member_id), (workspace_id, member_id)]


def test_rbac_owner_reconciliation_skips_writes_when_remote_state_matches(
    members: tuple[str, str, str],
    rbac_access: tuple[DeploymentWorkspaceMemberAccessGateway, RecordedRoleAssignments],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace_id, old_owner_id, new_owner_id = members
    gateway, replace = rbac_access
    normal_role = RBACRole(
        id="role-normal",
        name="Normal",
        type="",
        category="global_system_default",
        role_tag="normal",
        is_builtin=True,
    )
    owner_role = RBACRole(
        id="role-owner",
        name="Owner",
        type="",
        category="global_system_default",
        role_tag="owner",
        is_builtin=True,
    )

    def get_roles(tenant_id: str, account_id: str | None, member_account_id: str) -> MemberRolesResponse:
        del tenant_id, account_id
        roles = [owner_role] if member_account_id == new_owner_id else [normal_role]
        return MemberRolesResponse(account_id=member_account_id, roles=roles)

    monkeypatch.setattr(RBACService.MemberRoles, "get", get_roles)

    gateway.reconcile_owner(workspace_id, old_owner_id, new_owner_id, actor_id=None)

    assert replace.calls == []
