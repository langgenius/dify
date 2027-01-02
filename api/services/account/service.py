"""Account creation, registration and session use cases, independent of ORM and HTTP."""

from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from constants.languages import get_valid_language, language_timezone_mapping
from services.account.contracts import AccountCreation, SetupInput
from services.account.login_service import AccountSessionGateway, ConsoleAuthSecurityGateway
from services.account_errors import (
    AccountEmailDomainSuspendedError,
    AccountLoginError,
    AccountNormalizedEmailAlreadyInUseError,
    AccountNotFoundError,
    AccountPasswordError,
    AccountRegisterError,
    SeatsLimitExceededError,
)
from services.account_ports import AccountPasswordHasher
from services.entities.account_entities import (
    AccountCredentials,
    AccountPasswordDigest,
    AccountSessionTokens,
    AccountSnapshot,
)
from services.entities.account_login_entities import AccountSessionPreparation
from services.errors.workspace import (
    WorkSpaceNotAllowedCreateError,
    WorkspacePostCommitNotificationError,
    WorkspacesLimitExceededError,
)
from services.workspace.contracts import CreatedWorkspace


class AccountLifecycleStore(Protocol):
    def get(self, account_id: str) -> AccountSnapshot | None: ...

    def find_by_email(self, email: str) -> AccountSnapshot | None: ...

    def normalized_email_exists(self, email: str) -> bool: ...

    def create(self, creation: AccountCreation) -> AccountSnapshot: ...

    def prepare_session(self, account_id: str, preparation: AccountSessionPreparation) -> bool:
        """Record login metadata and conditionally activate pending or uninitialized accounts.

        Locks the account row so conditional status transitions cannot race with
        concurrent updates. Returns ``False`` if the account does not exist;
        otherwise updates login timestamps/IP and applies only the status
        transitions explicitly requested in ``preparation``.
        """
        ...

    def get_credentials(self, account_id: str) -> AccountCredentials | None: ...

    def update_password(self, account_id: str, password: AccountPasswordDigest) -> AccountSnapshot | None: ...

    def set_email(self, account_id: str, email: str) -> None: ...


class AccountLifecyclePolicy(Protocol):
    def is_registration_allowed(self) -> bool: ...

    def has_account_capacity(self) -> bool: ...

    def get_email_freeze_type(self, email: str) -> str | None: ...

    def is_workspace_creation_allowed(self) -> bool: ...

    def has_workspace_capacity(self) -> bool: ...

    def validate_timezone(self, timezone: str) -> str: ...

    def try_join_default_workspace(self, account_id: str) -> None: ...


class AccountWorkspaceProvisioner(Protocol):
    def create_owner_workspace(
        self, account_id: str, *, name: str | None = None, is_setup: bool = False, if_missing: bool = False
    ) -> CreatedWorkspace | None: ...

    def create_registered_account_with_owner_workspace(self, creation: AccountCreation) -> str: ...


class AccountService:
    def __init__(
        self,
        *,
        accounts: AccountLifecycleStore,
        policies: AccountLifecyclePolicy,
        passwords: AccountPasswordHasher,
        workspaces: AccountWorkspaceProvisioner,
        sessions: AccountSessionGateway,
        security: ConsoleAuthSecurityGateway,
        now: Callable[[], datetime],
    ) -> None:
        self._accounts = accounts
        self._policies = policies
        self._passwords = passwords
        self._workspaces = workspaces
        self._sessions = sessions
        self._security = security
        self._now = now

    def get_account_by_id(self, account_id: str) -> AccountSnapshot | None:
        return self._accounts.get(account_id)

    def get_account_by_email_with_case_fallback(self, email: str) -> AccountSnapshot | None:
        return self._accounts.find_by_email(email)

    def authenticate(self, email: str, password: str) -> AccountSnapshot:
        account = self.get_account_by_email_with_case_fallback(email)
        if account is None:
            raise AccountNotFoundError()
        if account.status == "banned":
            raise AccountLoginError("Account is banned.")
        credentials = self._accounts.get_credentials(account.id)
        if (
            not credentials
            or not credentials.password_hash
            or not credentials.password_salt
            or not self._passwords.verify(
                password, password_hash=credentials.password_hash, password_salt=credentials.password_salt
            )
        ):
            raise AccountPasswordError("Invalid email or password.")
        return account

    def reset_login_failures(self, email: str) -> None:
        self._security.reset_login_failures(email)

    def reset_password(self, account_id: str, password: str, *, email: str) -> None:
        if self._accounts.update_password(account_id, self._passwords.hash(password)) is None:
            raise AccountNotFoundError()
        self.reset_login_failures(email)

    def set_email(self, account_id: str, email: str) -> None:
        self._accounts.set_email(account_id, email)

    def create_account(
        self,
        email: str,
        name: str,
        interface_language: str,
        password: str | None = None,
        interface_theme: str = "light",
        is_setup: bool = False,
        timezone: str | None = None,
        ip_address: str | None = None,
        check_normalized_email: bool = False,
        *,
        status: str = "active",
        initialized: bool = False,
        account_id: str | None = None,
    ) -> AccountSnapshot:
        if not self._policies.is_registration_allowed() and not is_setup:
            raise AccountNotFoundError("Account registration is disabled.")
        if check_normalized_email and self._accounts.normalized_email_exists(email):
            raise AccountNormalizedEmailAlreadyInUseError("An account with an equivalent email already exists.")
        if not self._policies.has_account_capacity():
            raise SeatsLimitExceededError("licensed seats limit exceeded")
        freeze_type = self._policies.get_email_freeze_type(email)
        if freeze_type == "email_domain_suspended":
            raise AccountEmailDomainSuspendedError()
        if freeze_type:
            raise AccountRegisterError(
                "This email account has been deleted within the past "
                "30 days and is temporarily unavailable for new account registration"
            )
        resolved_timezone = (
            self._policies.validate_timezone(timezone)
            if timezone is not None
            else language_timezone_mapping.get(interface_language, "UTC")
        )
        return self._accounts.create(
            AccountCreation(
                email=email,
                name=name,
                interface_language=interface_language,
                interface_theme=interface_theme,
                timezone=resolved_timezone,
                password=self._passwords.hash(password) if password else None,
                ip_address=ip_address,
                check_normalized_email=check_normalized_email,
                status=status,
                initialized_at=self._now() if initialized else None,
                id=account_id or str(uuid4()),
            )
        )

    def create_account_and_tenant(
        self,
        email: str,
        name: str,
        interface_language: str,
        password: str | None = None,
        timezone: str | None = None,
        ip_address: str | None = None,
        check_normalized_email: bool = False,
    ) -> AccountSnapshot:
        if not self._policies.is_registration_allowed():
            raise AccountNotFoundError("Account registration is disabled.")
        if check_normalized_email and self._accounts.normalized_email_exists(email):
            raise AccountNormalizedEmailAlreadyInUseError("An account with an equivalent email already exists.")
        if not self._policies.has_account_capacity():
            raise SeatsLimitExceededError("licensed seats limit exceeded")
        if not self._policies.is_workspace_creation_allowed():
            raise WorkSpaceNotAllowedCreateError()
        if not self._policies.has_workspace_capacity():
            raise WorkspacesLimitExceededError()
        freeze_type = self._policies.get_email_freeze_type(email)
        if freeze_type == "email_domain_suspended":
            raise AccountEmailDomainSuspendedError()
        if freeze_type:
            raise AccountRegisterError(
                "This email account has been deleted within the past "
                "30 days and is temporarily unavailable for new account registration"
            )
        resolved_timezone = (
            self._policies.validate_timezone(timezone)
            if timezone is not None
            else language_timezone_mapping.get(interface_language, "UTC")
        )
        account_id = self._workspaces.create_registered_account_with_owner_workspace(
            AccountCreation(
                email=email,
                name=name,
                interface_language=interface_language,
                interface_theme="light",
                timezone=resolved_timezone,
                password=self._passwords.hash(password) if password else None,
                ip_address=ip_address,
                check_normalized_email=check_normalized_email,
            )
        )
        account = self._accounts.get(account_id)
        if account is None:
            raise AccountNotFoundError()
        return account

    def register(
        self,
        email: str,
        name: str,
        password: str | None = None,
        language: str | None = None,
        status: str | None = None,
        is_setup: bool = False,
        create_workspace_required: bool = True,
        timezone: str | None = None,
        ip_address: str | None = None,
        check_normalized_email: bool = True,
    ) -> AccountSnapshot:
        try:
            account = self.create_account(
                email=email,
                name=name,
                interface_language=get_valid_language(language),
                password=password,
                is_setup=is_setup,
                timezone=timezone,
                ip_address=ip_address,
                check_normalized_email=check_normalized_email,
                status=status or "active",
                initialized=True,
            )
            try:
                if (
                    create_workspace_required
                    and self._policies.is_workspace_creation_allowed()
                    and self._policies.has_workspace_capacity()
                ):
                    # Another request can consume the last slot after the
                    # precheck. Preserve registration's existing policy of
                    # creating the account and skipping its workspace when
                    # capacity is exhausted.
                    with suppress(WorkspacesLimitExceededError):
                        self._workspaces.create_owner_workspace(account.id)
            finally:
                self._policies.try_join_default_workspace(account.id)
            return account
        except WorkSpaceNotAllowedCreateError as exc:
            raise AccountRegisterError("Workspace is not allowed to create.") from exc
        except (SeatsLimitExceededError, AccountRegisterError):
            raise
        except Exception as exc:
            raise AccountRegisterError(f"Registration failed: {exc}") from exc

    def login(self, account_id: str, *, ip_address: str) -> AccountSessionTokens:
        prepared = self._accounts.prepare_session(
            account_id,
            AccountSessionPreparation(logged_in_at=self._now(), ip_address=ip_address, activate_pending_account=True),
        )
        if not prepared:
            raise AccountNotFoundError()
        return self._sessions.issue(account_id)


class InstallationStore(Protocol):
    def mark_setup(self, *, attempt_id: str) -> None: ...

    def reset_setup(self, *, attempt_id: str, account_id: str, workspace_id: str | None) -> None: ...


class InstallationTelemetry(Protocol):
    def report(self) -> None: ...


class InstallationCredentialKeys(Protocol):
    def provision(self) -> str: ...


class AccountSetupProvisioner:
    def __init__(
        self,
        *,
        accounts: AccountService,
        workspaces: AccountWorkspaceProvisioner,
        installation: InstallationStore,
        telemetry: InstallationTelemetry,
        credential_keys: InstallationCredentialKeys,
    ) -> None:
        self._accounts = accounts
        self._workspaces = workspaces
        self._installation = installation
        self._telemetry = telemetry
        self._credential_keys = credential_keys

    def provision(self, setup: SetupInput) -> None:
        # Persist caller-owned identities so compensation can reconcile commits
        # whose acknowledgements were lost between the database and this process.
        attempt_id = str(uuid4())
        account_id = str(uuid4())
        workspace_id: str | None = None
        try:
            account = self._accounts.create_account(
                email=setup.email,
                name=setup.name,
                interface_language=get_valid_language(setup.language),
                password=setup.password,
                ip_address=setup.ip_address,
                is_setup=True,
                initialized=True,
                account_id=account_id,
            )
            workspace = self._workspaces.create_owner_workspace(account.id, is_setup=True, if_missing=True)
            workspace_id = workspace.id if workspace is not None else None
            self._installation.mark_setup(attempt_id=attempt_id)
        except Exception as exc:
            if isinstance(exc, WorkspacePostCommitNotificationError):
                workspace_id = exc.workspace_id
            self._installation.reset_setup(
                attempt_id=attempt_id,
                account_id=account_id,
                workspace_id=workspace_id,
            )
            raise ValueError(f"Setup failed: {exc}") from exc
        # Keep the committed installation identity on KMS/storage failure. An
        # explicit provisioning retry must recover the same external key.
        self._credential_keys.provision()
        self._telemetry.report()
