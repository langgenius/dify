"""Internal workspace creation and membership use cases."""

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from typing import Protocol

from enums.account import TenantAccountRole
from services.account.contracts import AccountCreation
from services.account_errors import AccountNormalizedEmailAlreadyInUseError, AccountNotFoundError
from services.entities.account_entities import AccountSnapshot
from services.errors.workspace import (
    ActiveWorkspaceAlreadyExistsError,
    InvalidWorkspaceMemberRoleError,
    WorkSpaceNotAllowedCreateError,
    WorkspaceNotFoundError,
    WorkspaceOwnerNotFoundError,
    WorkspacePostCommitNotificationError,
    WorkspacesLimitExceededError,
)
from services.workspace.contracts import CreatedWorkspace, WorkspaceActivation, WorkspaceCreation, WorkspaceMembership

logger = logging.getLogger(__name__)


class WorkspaceOwnerQuery(Protocol):
    def find_first_by_email(self, email: str) -> AccountSnapshot | None: ...

    def get(self, account_id: str) -> AccountSnapshot | None: ...

    def normalized_email_exists(self, email: str) -> bool: ...


class WorkspaceCreationPolicy(Protocol):
    def is_workspace_creation_allowed(self) -> bool: ...

    def has_workspace_capacity(self) -> bool: ...


class WorkspaceQuotaGuard(Protocol):
    def acquire(self) -> AbstractContextManager[Callable[[], None]]: ...


class WorkspaceMembershipQuery(Protocol):
    def list_ids_for_account(self, account_id: str) -> tuple[str, ...]: ...

    def has_active_for_account(self, account_id: str) -> bool: ...


class WorkspaceProvisioningStore(Protocol):
    def get_activation(self, account_id: str) -> WorkspaceActivation: ...

    def provision(
        self,
        prepare: Callable[[], WorkspaceCreation],
        *,
        owner_id: str | None,
        account: AccountCreation | None = None,
        only_if_no_active_workspace: bool = False,
        only_if_no_usable_workspace: bool = False,
        set_as_current: bool = False,
        before_commit: Callable[[], None],
        first_workspace_after_joining: str | None = None,
        requested_workspace: tuple[str, str] | None = None,
    ) -> CreatedWorkspace | None:
        """Hold the owner lock from eligibility checks through commit.

        If a joined workspace ID is supplied, create only for an existing active
        account with no recorded creation and no active membership other than
        that workspace. If ``only_if_no_usable_workspace`` is set, create only
        for an active account with no ``normal`` workspace where its seat is
        ``active``. Ineligible calls skip preparation and return None.
        A requested (ID, name) is reserved by the workspace primary key before
        preparation can create resources for the ID.
        """
        ...


class WorkspaceProvisioningEffects(Protocol):
    def prepare(self, name: str, *, workspace_id: str | None = None) -> WorkspaceCreation: ...

    def bind_owner(self, workspace_id: str, account_id: str) -> None: ...

    def created(self, workspace: CreatedWorkspace, *, owner_id: str | None) -> None: ...

    def join_default_workspace(self, account_id: str) -> None: ...


class WorkspaceMemberWriter(Protocol):
    def join_member(
        self,
        *,
        workspace_id: str,
        account_id: str,
        email: str,
        role: TenantAccountRole,
        operator_account_id: str | None,
    ) -> WorkspaceMembership: ...


class WorkspaceProvisioningService:
    def __init__(
        self,
        *,
        owners: WorkspaceOwnerQuery,
        provisioning: WorkspaceProvisioningStore,
        effects: WorkspaceProvisioningEffects,
        policies: WorkspaceCreationPolicy,
        quota_guard: WorkspaceQuotaGuard,
        memberships: WorkspaceMembershipQuery,
        members: WorkspaceMemberWriter,
    ) -> None:
        self._owners = owners
        self._provisioning = provisioning
        self._effects = effects
        self._policies = policies
        self._quota_guard = quota_guard
        self._memberships = memberships
        self._members = members

    def create_sandbox_if_no_usable_workspace(self, account_id: str, *, name: str) -> CreatedWorkspace:
        """Create a Sandbox owner workspace and make it current when the account has no usable workspace.

        Preconditions: ``account_id`` identifies an admitted active account and ``name`` is already
        validated by the caller.
        Postconditions: holds the account row lock (and global quota guard when configured) while
        re-checking that no ``Tenant.status == normal`` membership has ``TenantAccountJoin.status == active``,
        commits the new owner workspace as ``current=True`` (clearing previous ``current`` flags),
        and publishes post-commit notifications. Raises ``ActiveWorkspaceAlreadyExistsError`` when
        a usable workspace already exists or was created concurrently.
        """
        workspace = self._create(
            name=name,
            owner_id=account_id,
            enforce_capacity=True,
            only_if_no_usable_workspace=True,
            set_as_current=True,
        )
        if workspace is None:
            raise ActiveWorkspaceAlreadyExistsError()
        return workspace

    def activate(self, account_id: str, *, name: str | None = None) -> WorkspaceActivation:
        """Create a workspace only if the admitted Account has no usable membership.

        A supplied name is already validated by the caller. Automatic Console
        provisioning omits the name and uses the Account's default workspace name;
        a closed Account cannot provision automatically. The store locks the
        Account through the existence check, preparation and commit. Retries reuse
        membership and preserve the first creation time. A missing Account or denied
        creation leaves workspace rows unchanged.
        """
        if name is None:
            name = self._default_workspace_name(account_id)
        self._provision_activation_workspace(account_id, name=name, only_if_no_active_workspace=True)
        activation = self._provisioning.get_activation(account_id)
        if activation.workspace_id is None:
            raise WorkspaceNotFoundError()
        return activation

    def provision_first_workspace_after_invitation(self, account_id: str, *, joined_workspace_id: str) -> None:
        """After a verified acceptance, try to create the invitee's first owned workspace.

        The joined team must be the account's only active workspace. Preserve its
        selection and respect the workspace creation policy. The shared creation
        path checks license capacity, but only Enterprise enforces a workspace
        count limit. Publish the workspace-created effect only after creation commits.
        """
        with suppress(WorkSpaceNotAllowedCreateError, WorkspacesLimitExceededError):
            self._provision_activation_workspace(
                account_id,
                name=self._default_workspace_name(account_id),
                first_workspace_after_joining=joined_workspace_id,
            )

    def _default_workspace_name(self, account_id: str) -> str:
        """Name a workspace for an existing account that can provision automatically."""
        owner = self._owners.get(account_id)
        if owner is None:
            raise WorkspaceOwnerNotFoundError()
        if owner.status == "closed":
            raise WorkSpaceNotAllowedCreateError()
        suffix = "'s Workspace"
        return f"{owner.name[: 255 - len(suffix)]}{suffix}"

    def _provision_activation_workspace(
        self,
        account_id: str,
        *,
        name: str,
        only_if_no_active_workspace: bool = False,
        first_workspace_after_joining: str | None = None,
    ) -> None:
        """Prepare an eligible account's workspace and notify only after the store commits."""

        self._create(
            name=name,
            owner_id=account_id,
            enforce_capacity=True,
            only_if_no_active_workspace=only_if_no_active_workspace,
            first_workspace_after_joining=first_workspace_after_joining,
        )

    def create(self, *, name: str, owner_email: str | None = None, workspace_id: str | None = None) -> CreatedWorkspace:
        """Create a workspace with defaults and an optional existing owner.

        Internal callers may supply a fresh UUID so they can confirm the resulting
        workspace and owner membership even if the HTTP response is lost.
        """
        owner_id = None
        if owner_email is not None:
            owner = self._owners.find_first_by_email(owner_email)
            if owner is None:
                raise WorkspaceOwnerNotFoundError()
            owner_id = owner.id
            if not self._policies.has_workspace_capacity():
                raise WorkspacesLimitExceededError()
        workspace = self._create(
            name=name, owner_id=owner_id, enforce_capacity=owner_id is not None, workspace_id=workspace_id
        )
        assert workspace is not None
        return workspace

    def create_owner_workspace(
        self, account_id: str, *, name: str | None = None, is_setup: bool = False, if_missing: bool = False
    ) -> CreatedWorkspace | None:
        if if_missing and self._memberships.list_ids_for_account(account_id):
            return None
        if not is_setup and not self._policies.is_workspace_creation_allowed():
            raise WorkSpaceNotAllowedCreateError()
        if not self._policies.has_workspace_capacity():
            raise WorkspacesLimitExceededError()
        owner = self._owners.get(account_id)
        if owner is None:
            raise AccountNotFoundError()
        return self._create(name=name or f"{owner.name}'s Workspace", owner_id=owner.id, enforce_capacity=True)

    def _create(
        self,
        *,
        name: str,
        owner_id: str | None,
        enforce_capacity: bool,
        account: AccountCreation | None = None,
        only_if_no_active_workspace: bool = False,
        only_if_no_usable_workspace: bool = False,
        set_as_current: bool = False,
        first_workspace_after_joining: str | None = None,
        workspace_id: str | None = None,
    ) -> CreatedWorkspace | None:
        def provision(before_commit: Callable[[], None]) -> CreatedWorkspace | None:
            conditional_creation = (
                only_if_no_active_workspace or only_if_no_usable_workspace or first_workspace_after_joining is not None
            )
            if enforce_capacity and not conditional_creation and not self._policies.has_workspace_capacity():
                raise WorkspacesLimitExceededError()

            def prepare() -> WorkspaceCreation:
                # Conditional calls reach preparation only after the locked owner is eligible.
                if conditional_creation:
                    if not self._policies.is_workspace_creation_allowed():
                        raise WorkSpaceNotAllowedCreateError()
                    if not self._policies.has_workspace_capacity():
                        raise WorkspacesLimitExceededError()
                before_commit()
                creation = (
                    self._effects.prepare(name)
                    if workspace_id is None
                    else self._effects.prepare(name, workspace_id=workspace_id)
                )
                if owner_id is not None:
                    self._effects.bind_owner(creation.id, owner_id)
                return creation

            return self._provisioning.provision(
                prepare,
                owner_id=owner_id,
                account=account,
                only_if_no_active_workspace=only_if_no_active_workspace,
                only_if_no_usable_workspace=only_if_no_usable_workspace,
                set_as_current=set_as_current,
                before_commit=before_commit,
                first_workspace_after_joining=first_workspace_after_joining,
                requested_workspace=(workspace_id, name) if workspace_id is not None else None,
            )

        if enforce_capacity:
            # This global guard, unlike an owner-row lock, also serializes
            # creations for different accounts. The repository commits before
            # returning, so the next capacity read observes the completed write.
            with self._quota_guard.acquire() as assert_quota_guard_owned:
                workspace = provision(assert_quota_guard_owned)
        else:
            workspace = provision(lambda: None)
        if workspace is not None:
            try:
                self._effects.created(workspace, owner_id=owner_id)
            except Exception as error:
                # Persistence has already committed. Preserve that identity so a
                # caller which owns compensation can remove precisely this aggregate.
                raise WorkspacePostCommitNotificationError(workspace.id, error) from error
        return workspace

    def create_with_owner_workspace(
        self,
        *,
        email: str,
        name: str,
        interface_language: str,
        timezone: str,
        ip_address: str,
    ) -> str:
        if self._owners.normalized_email_exists(email):
            raise AccountNormalizedEmailAlreadyInUseError
        account = AccountCreation(
            email=email,
            name=name,
            interface_language=interface_language,
            interface_theme="light",
            timezone=timezone,
            ip_address=ip_address,
            check_normalized_email=True,
        )
        self._create(name=f"{name}'s Workspace", owner_id=account.id, enforce_capacity=True, account=account)
        self._effects.join_default_workspace(account.id)
        return account.id

    def create_registered_account_with_owner_workspace(self, creation: AccountCreation) -> str:
        """Persist registration's account, owner workspace and membership together."""
        if self._owners.normalized_email_exists(creation.email):
            raise AccountNormalizedEmailAlreadyInUseError
        try:
            self._create(
                name=f"{creation.name}'s Workspace",
                owner_id=creation.id,
                enforce_capacity=True,
                account=creation,
            )
        except WorkspacePostCommitNotificationError:
            # The account, owner workspace, and membership are already committed.
            # Registration must continue with that known identity instead of
            # presenting the completed write as a rollback-safe failure.
            logger.exception("Workspace creation notification failed after registration was committed")
        try:
            self._effects.join_default_workspace(creation.id)
        except Exception:
            # This is also a post-commit integration. It must not invalidate the
            # locally committed registration or make its verified token reusable.
            logger.exception("Failed to join the default workspace after registration was committed")
        return creation.id

    def ensure_owner_workspace(self, account_id: str) -> None:
        owner = self._owners.get(account_id)
        if owner is None:
            raise AccountNotFoundError
        if self._memberships.has_active_for_account(account_id):
            return
        self._create(
            name=f"{owner.name}'s Workspace",
            owner_id=account_id,
            enforce_capacity=True,
            only_if_no_active_workspace=True,
        )

    def join_member(
        self,
        *,
        workspace_id: str,
        account_id: str,
        email: str,
        role: str,
        operator_account_id: str | None,
    ) -> WorkspaceMembership:
        try:
            member_role = TenantAccountRole(role)
        except ValueError as exc:
            raise InvalidWorkspaceMemberRoleError("invalid workspace member role.") from exc
        if member_role == TenantAccountRole.OWNER:
            raise InvalidWorkspaceMemberRoleError("cannot join workspace as owner.")
        return self._members.join_member(
            workspace_id=workspace_id,
            account_id=account_id,
            email=email,
            role=member_role,
            operator_account_id=operator_account_id,
        )
