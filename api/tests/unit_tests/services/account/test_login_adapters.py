from __future__ import annotations

import logging
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Never, override
from unittest.mock import MagicMock, call

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from extensions.ext_redis import RedisClientWrapper
from libs.helper import RateLimiter
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.human_input_v2 import ContactSubjectType, HumanInputContactIdentity
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.account_activation_repository import SQLAlchemyAccountActivationRepository
from repositories.human_input_v2.contact import ContactError, ContactErrorCode
from repositories.human_input_v2.sqlalchemy_contact_repository import SQLAlchemyContactRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services import account_errors
from services.account import login_adapters as adapters
from services.account.adapters import (
    BillingAccountActivationEligibility,
    BillingWorkspaceMembershipCache,
    DeploymentWorkspaceInvitePolicy,
    RBACWorkspaceMemberAccessSync,
    RedisInvitationTokenStore,
)
from services.account_activation_service import (
    AccountActivationRepository,
    AccountActivationService,
    InvitationTokenStore,
)
from services.email_code_login_challenge import (
    EmailCodeLoginChallengeResult,
    EmailCodeLoginChallengeStatus,
    EmailCodeLoginChallengeUnavailableError,
)
from services.entities.account_activation_entities import (
    AccountInvitation,
    AccountSetup,
    ActivationCommand,
    ActivationPersistenceResult,
    InvitationLookup,
    InvitationToken,
)
from services.entities.account_entities import AccountSessionTokens
from services.entities.account_login_entities import (
    EmailCodeChallengeStatus,
    EmailCodeLoginCommand,
    EmailCodeSendCommand,
    LoginMode,
    PasswordLoginCommand,
    RefreshAccountStatus,
)
from services.errors.workspace import WorkspaceInvitationQuotaError
from services.turnstile_service import TurnstileChallengeRejectedError, TurnstileUpstreamError
from services.workspace import gateways
from tests.helpers.unit.account_domain import AccountDomain
from tests.helpers.unit.redis_commands import RedisCommandEmulator
from tests.unit_tests.services.account.test_login_service import Dependencies


class FakeRateLimiter(RateLimiter):
    def __init__(self, *, limited: bool = False, time_window: int = 300) -> None:
        self.limited = limited
        self.time_window = time_window
        self.recorded: list[str] = []

    @override
    def is_rate_limited(self, email: str) -> bool:
        return self.limited

    @override
    def increment_rate_limit(self, email: str) -> None:
        self.recorded.append(email)

    @override
    @contextmanager
    def reserve(self, email: str) -> Generator[bool]:
        yield not self.limited
        if not self.limited:
            self.recorded.append(email)


@dataclass
class FakeTask:
    calls: list[dict[str, object]] = field(default_factory=list)

    def delay(self, **kwargs: object) -> None:
        self.calls.append(kwargs)


@dataclass
class _InvitationQuota:
    error: WorkspaceInvitationQuotaError | None = None
    checked_workspaces: list[str] = field(default_factory=list)

    @contextmanager
    def acquire(self, workspace_id: str) -> Generator[object]:
        yield workspace_id

    def check_invitation_quota(self, workspace_id: str) -> None:
        self.checked_workspaces.append(workspace_id)
        if self.error is not None:
            raise self.error


class _UnexpectedInvitationTokenStore(InvitationTokenStore):
    def _unexpected(self) -> Never:
        raise AssertionError("invitation token store should not be used")

    def claim(self, invitation: InvitationLookup, *, require_unused_membership: bool) -> str | None:
        del invitation, require_unused_membership
        return self._unexpected()

    def release(self, invitation: InvitationLookup, claim_id: str) -> None:
        del invitation, claim_id
        self._unexpected()

    def complete_activation(self, invitation: InvitationLookup, claim_id: str) -> None:
        del invitation, claim_id
        self._unexpected()

    def complete_membership(self, invitation: InvitationLookup, claim_id: str) -> None:
        del invitation, claim_id
        self._unexpected()

    def is_membership_consumed(self, invitation: InvitationLookup) -> bool:
        del invitation
        return self._unexpected()

    def find(self, invitation: InvitationLookup) -> InvitationToken | None:
        del invitation
        return self._unexpected()

    def revoke_subject(self, workspace_id: str, account_id: str) -> None:
        del workspace_id, account_id
        self._unexpected()


class _UnexpectedAccountActivationRepository(AccountActivationRepository):
    def resolve(self, invitation: InvitationToken) -> AccountInvitation | None:
        del invitation
        raise AssertionError("account activation repository should not be used")

    def activate(
        self,
        invitation: AccountInvitation,
        *,
        role: str,
        setup: AccountSetup | None,
        create_membership: bool = True,
    ) -> ActivationPersistenceResult | None:
        del invitation, role, setup, create_membership
        raise AssertionError("account activation repository should not be used")


def _persist_account(session: Session) -> Account:
    account = Account(name="User", email="user@example.com")
    account.id = "account-1"
    session.add(account)
    session.commit()
    return account


@pytest.mark.parametrize("seats", [False, True])
def test_invitation_gateway_translates_membership_quota_for_login(seats: bool) -> None:
    quotas = _InvitationQuota(error=WorkspaceInvitationQuotaError(seats=seats))
    tokens = _UnexpectedInvitationTokenStore()
    accounts = _UnexpectedAccountActivationRepository()
    gateway = adapters.AccountActivationConsoleAuthInvitationGateway(
        tokens=tokens,
        accounts=accounts,
        activation=AccountActivationService(
            tokens=tokens,
            accounts=accounts,
            workspace_policy=DeploymentWorkspaceInvitePolicy(),
            eligibility=BillingAccountActivationEligibility(enabled=False),
            invitation_admission=quotas,
            capacity=_OpenCapacity(),
            membership_cache=BillingWorkspaceMembershipCache(enabled=False),
            member_access_sync=RBACWorkspaceMemberAccessSync(enabled=False),
        ),
        quotas=quotas,
    )

    with pytest.raises(account_errors.LoginInvitationQuotaError) as raised:
        gateway.check_membership_quota("workspace-1")

    assert raised.value.seats is seats
    assert quotas.checked_workspaces == ["workspace-1"]


def test_invitation_gateway_restores_editor_membership_without_revoking_token(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis, commands = redis_transport
    payload = (
        b'{"account_id":"account-1","email":"user@example.com","workspace_id":"workspace-1",'
        b'"role":"editor","requires_setup":false}'
    )
    commands.side_effect = lambda command, key, *_args, **_kwargs: (
        None if command == "GET" and str(key).endswith(":state") else payload
    )
    with sqlite_session_factory.begin() as session:
        account = Account(name="User", email="user@example.com", status=AccountStatus.ACTIVE)
        account.id = "account-1"
        tenant = Tenant(name="Workspace")
        tenant.id = "workspace-1"
        session.add_all([account, tenant])
    tokens = RedisInvitationTokenStore(redis=redis)
    monkeypatch.setattr(
        tokens,
        "claim",
        lambda _invitation, *, require_unused_membership: "claim-1" if require_unused_membership else None,
    )
    monkeypatch.setattr(tokens, "complete_membership", lambda _invitation, _claim_id: None)
    accounts = SQLAlchemyAccountActivationRepository(sqlite_session_factory)
    quotas = _InvitationQuota()
    activation = AccountActivationService(
        tokens=tokens,
        accounts=accounts,
        workspace_policy=DeploymentWorkspaceInvitePolicy(),
        eligibility=BillingAccountActivationEligibility(enabled=False),
        invitation_admission=quotas,
        capacity=_OpenCapacity(),
        membership_cache=BillingWorkspaceMembershipCache(enabled=False),
        member_access_sync=RBACWorkspaceMemberAccessSync(enabled=False),
    )
    gateway = adapters.AccountActivationConsoleAuthInvitationGateway(
        tokens=tokens,
        accounts=accounts,
        activation=activation,
        quotas=quotas,
    )

    assert gateway.ensure_membership(account_id="different-account", email="user@example.com", token="token-1") is False
    with sqlite_session_factory() as session:
        assert session.scalar(select(TenantAccountJoin)) is None
    assert gateway.ensure_membership(account_id="account-1", email="user@example.com", token="token-1") is True

    with sqlite_session_factory() as session:
        persisted = session.get(Account, "account-1")
        membership = session.scalar(select(TenantAccountJoin))
        assert persisted is not None
        assert persisted.id == "account-1"
        assert persisted.status == AccountStatus.ACTIVE
        assert persisted.name == "User"
        assert membership is not None
        assert membership.role == TenantAccountRole.EDITOR
        assert membership.current is True
    assert not any(command.args and command.args[0] == "DEL" for command in commands.call_args_list)


def test_login_admits_invitation_under_prefixed_key_before_membership_acceptance(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis, commands = redis_transport
    config_overrides(REDIS_KEY_PREFIX="enterprise-a")
    stored: dict[str, object] = {}

    def execute(command: object, *args: object, **_kwargs: object) -> object:
        operation, key = str(command).upper(), str(args[0])
        if operation == "SETEX":
            stored[key] = args[2]
            return True
        if operation == "GET":
            return stored.get(key)
        if operation == "PTTL":
            return 3600 if key in stored else -2
        if operation == "SET" and "NX" in args and key not in stored:
            stored[key] = b"1"
            return True
        return None

    commands.side_effect = execute
    with sqlite_session_factory.begin() as session:
        account = Account(
            name="User",
            email="user@example.com",
            status=AccountStatus.ACTIVE,
            password="hash",
            password_salt="salt",
        )
        account.id = "account-1"
        workspace = Tenant(name="Workspace")
        workspace.id = "workspace-1"
        session.add_all([account, workspace])
    tokens = RedisInvitationTokenStore(redis=redis)
    token = tokens.create(
        InvitationToken(
            account_id="account-1",
            email="user@example.com",
            workspace_id="workspace-1",
            role="editor",
            requires_setup=False,
        )
    )
    monkeypatch.setattr(
        tokens,
        "claim",
        lambda _invitation, *, require_unused_membership: "claim-1" if require_unused_membership else None,
    )
    monkeypatch.setattr(tokens, "complete_membership", lambda _invitation, _claim_id: None)
    activation_accounts = SQLAlchemyAccountActivationRepository(sqlite_session_factory)
    quotas = _InvitationQuota()
    gateway = adapters.AccountActivationConsoleAuthInvitationGateway(
        tokens=tokens,
        accounts=activation_accounts,
        activation=AccountActivationService(
            tokens=tokens,
            accounts=activation_accounts,
            workspace_policy=DeploymentWorkspaceInvitePolicy(),
            eligibility=BillingAccountActivationEligibility(enabled=False),
            invitation_admission=quotas,
            capacity=_OpenCapacity(),
            membership_cache=BillingWorkspaceMembershipCache(enabled=False),
            member_access_sync=RBACWorkspaceMemberAccessSync(enabled=False),
        ),
        quotas=quotas,
    )
    dependencies = Dependencies()
    dependencies.accounts = SQLAlchemyAccountRepository(sqlite_session_factory)  # type: ignore[assignment]
    dependencies.workspaces = WorkspaceRepository(sqlite_session_factory)  # type: ignore[assignment]
    dependencies.invitations = gateway  # type: ignore[assignment]
    result = dependencies.service().login_with_password(
        PasswordLoginCommand(email="user@example.com", password="password", invite_token=token, ip_address="127.0.0.1")
    )

    assert f"enterprise-a:member_invite:token:{token}" in stored
    assert result.workspace_found is None
    assert result.tokens == AccountSessionTokens(access_token="access", refresh_token="refresh", csrf_token="csrf")
    with sqlite_session_factory() as session:
        membership = session.scalar(select(TenantAccountJoin))
        assert membership is None


def test_security_gateway_owns_login_failure_state(redis_transport: tuple[RedisClientWrapper, MagicMock]) -> None:
    redis, commands = redis_transport
    commands.side_effect = [b"6", b"2", True, 1]
    gateway = adapters.RedisConsoleAuthSecurityGateway(redis=redis)

    assert gateway.is_login_limited("user@example.com") is True
    gateway.record_login_failure("user@example.com")
    gateway.reset_login_failures("user@example.com")

    key = "login_error_rate_limit:user@example.com"
    assert commands.call_args_list == [
        call("GET", key, keys=[key]),
        call("GET", key, keys=[key]),
        call("SETEX", key, adapters.dify_config.LOGIN_LOCKOUT_DURATION, 3),
        call("DEL", key),
    ]


def test_security_gateway_owns_email_send_ip_limit(
    redis_transport: tuple[RedisClientWrapper, MagicMock], config_overrides: Callable[..., None]
) -> None:
    redis, commands = redis_transport
    commands.side_effect = [None, b"2", None, True]
    config_overrides(EMAIL_SEND_IP_LIMIT_PER_MINUTE=1)
    gateway = adapters.RedisConsoleAuthSecurityGateway(redis=redis)

    assert gateway.is_email_send_ip_limited("127.0.0.1") is True
    freeze_key = "email_send_ip_limit_freeze:127.0.0.1"
    minute_key = "email_send_ip_limit_minute:127.0.0.1"
    hour_key = "email_send_ip_limit_hour:127.0.0.1"
    assert commands.call_args_list == [
        call("GET", freeze_key, keys=[freeze_key]),
        call("GET", minute_key, keys=[minute_key]),
        call("GET", hour_key, keys=[hour_key]),
        call("SET", hour_key, 1, "NX", "EX", 600),
    ]


def test_session_gateway_owns_refresh_token_storage(
    redis_transport: tuple[RedisClientWrapper, MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    redis, commands = redis_transport
    issued_payloads: list[dict[str, object]] = []

    class FakePassportService:
        def issue(self, payload: dict[str, object]) -> str:
            issued_payloads.append(payload)
            return "access"

    monkeypatch.setattr(adapters, "PassportService", FakePassportService)
    monkeypatch.setattr(adapters.secrets, "token_hex", lambda _length: "refresh")
    monkeypatch.setattr(adapters, "generate_csrf_token", lambda _account_id: "csrf")
    gateway = adapters.RedisAccountSessionGateway(redis=redis)

    result = gateway.issue("account-1")

    assert result == AccountSessionTokens(access_token="access", refresh_token="refresh", csrf_token="csrf")
    assert issued_payloads[0]["user_id"] == "account-1"
    expires_in = int(timedelta(days=adapters.dify_config.REFRESH_TOKEN_EXPIRE_DAYS).total_seconds())
    assert commands.call_args_list == [
        call("SETEX", "refresh_token:refresh", expires_in, "account-1"),
        call("SETEX", "account_refresh_token:account-1", expires_in, "refresh"),
    ]


def test_session_gateway_resolves_rotates_and_revokes_refresh_tokens(
    redis_transport: tuple[RedisClientWrapper, MagicMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    redis, commands = redis_transport
    commands.side_effect = [b"account-1", 1, 1, b"account-1", 1, 1]
    gateway = adapters.RedisAccountSessionGateway(redis=redis)
    monkeypatch.setattr(
        gateway,
        "_issue",
        lambda _account_id: AccountSessionTokens(
            access_token="new-access", refresh_token="new-refresh", csrf_token="csrf"
        ),
    )

    assert gateway.resolve_refresh_token("refresh") == "account-1"
    assert gateway.rotate(refresh_token="refresh", account_id="account-1").refresh_token == "new-refresh"
    gateway.revoke("stored-refresh")

    deleted_keys = [call.args[1] for call in commands.call_args_list if call.args[0] == "DEL"]
    assert deleted_keys == [
        "refresh_token:refresh",
        "refresh_token:stored-refresh",
    ]
    assert [call.args[3:] for call in commands.call_args_list if call.args[0] == "EVAL"] == [
        ("account_refresh_token:account-1", "refresh"),
        ("account_refresh_token:account-1", "stored-refresh"),
    ]
    assert commands.call_count == 6


def test_session_gateway_returns_none_for_unknown_refresh_token(
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    redis, commands = redis_transport
    commands.return_value = None

    assert adapters.RedisAccountSessionGateway(redis=redis).resolve_refresh_token("bad-token") is None


def test_workspace_provisioning_persists_owner_workspace(
    account_domain: AccountDomain,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    owner = account_domain.accounts.create_account("owner@example.com", "Owner", "en-US")
    identity_query = select(HumanInputContactIdentity.id).where(HumanInputContactIdentity.account_id == owner.id)
    original_contact_id = sqlite_session.scalars(identity_query).one()

    account_domain.provisioning.ensure_owner_workspace(owner.id)

    with sqlite_session_factory() as session:
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == owner.id))
        assert membership is not None
        assert membership.role == TenantAccountRole.OWNER
        assert session.get(Tenant, membership.tenant_id) is not None
        assert session.scalars(identity_query).one() == original_contact_id


def test_workspace_provisioning_rejects_missing_account(
    account_domain: AccountDomain,
) -> None:
    gateway = account_domain.provisioning

    with pytest.raises(account_errors.AccountNotFoundError):
        gateway.ensure_owner_workspace("missing-account")


@pytest.mark.parametrize(
    ("status", "with_workspace", "expected_status"),
    [
        (AccountStatus.ACTIVE, True, RefreshAccountStatus.READY),
        (AccountStatus.ACTIVE, False, RefreshAccountStatus.NOT_FOUND),
        (AccountStatus.BANNED, False, RefreshAccountStatus.BANNED),
    ],
)
def test_refresh_preparation_gateway_owns_account_state_query(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    status: AccountStatus,
    with_workspace: bool,
    expected_status: RefreshAccountStatus,
) -> None:
    account = _persist_account(sqlite_session)
    account.status = status
    if with_workspace:
        tenant = Tenant(name="Workspace")
        sqlite_session.add(tenant)
        sqlite_session.add(
            TenantAccountJoin(
                tenant_id=tenant.id,
                account_id=account.id,
                role=TenantAccountRole.OWNER,
                current=True,
            )
        )
    sqlite_session.commit()
    gateway = adapters.SQLAlchemyAccountRefreshPreparationGateway(
        accounts=SQLAlchemyAccountRepository(sqlite_session_factory)
    )

    assert gateway.prepare("account-1") == expected_status


@pytest.mark.parametrize(
    ("provider_error", "application_error", "level", "message", "has_exception_info"),
    [
        (
            TurnstileChallengeRejectedError(),
            account_errors.HumanVerificationRejectedError,
            logging.INFO,
            "Turnstile rejected an email-code verification challenge",
            False,
        ),
        (
            TurnstileUpstreamError(),
            account_errors.HumanVerificationUnavailableError,
            logging.WARNING,
            "Turnstile verification is unavailable",
            True,
        ),
    ],
)
def test_turnstile_gateway_maps_provider_failures(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    provider_error: Exception,
    application_error: type[Exception],
    level: int,
    message: str,
    has_exception_info: bool,
) -> None:
    def verify(**_kwargs: object) -> None:
        raise provider_error

    monkeypatch.setattr(adapters.TurnstileService, "verify", verify)

    with caplog.at_level(level, logger=adapters.__name__):
        with pytest.raises(application_error):
            adapters.TurnstileHumanVerificationGateway().verify(
                token="challenge",
                remote_ip="127.0.0.1",
                action="signin_code_verify",
            )

    record = caplog.records[-1]
    assert record.getMessage() == message
    assert (record.exc_info is not None) is has_exception_info


def test_provisioning_persists_account_contact_and_workspace_atomically(
    account_domain: AccountDomain,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    gateway = account_domain.provisioning

    account_id = gateway.create_with_owner_workspace(
        email="user@example.com",
        name="User",
        interface_language="en-US",
        timezone="UTC",
        ip_address="127.0.0.1",
    )

    with sqlite_session_factory() as session:
        account = session.get(Account, account_id)
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == account_id))
        assert account is not None
        assert account.normalized_email == "user@example.com"
        assert account.timezone == "UTC"
        assert membership is not None
        contact = session.scalars(
            select(HumanInputContactIdentity).where(HumanInputContactIdentity.account_id == account_id)
        ).one()
        assert contact.subject_type == ContactSubjectType.ACCOUNT


def test_provisioning_rolls_back_when_contact_creation_fails(
    account_domain: AccountDomain,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway = account_domain.provisioning

    def fail_contact(*_args: object, **_kwargs: object) -> None:
        raise ContactError(ContactErrorCode.CONFLICT, "Contact creation failed")

    monkeypatch.setattr(SQLAlchemyContactRepository, "provision_account_backed_contact", fail_contact)

    with pytest.raises(ContactError, match="Contact creation failed"):
        gateway.create_with_owner_workspace(
            email="user@example.com",
            name="User",
            interface_language="en-US",
            timezone="UTC",
            ip_address="127.0.0.1",
        )

    with sqlite_session_factory() as session:
        assert session.scalar(select(Account)) is None
        assert session.scalar(select(HumanInputContactIdentity)) is None
        assert session.scalar(select(Tenant)) is None
        assert session.scalar(select(TenantAccountJoin)) is None


def test_provisioning_rolls_back_account_and_contact_when_workspace_creation_fails(
    account_domain: AccountDomain,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway = account_domain.provisioning

    def fail_key_pair(*_args: object, **_kwargs: object) -> None:
        raise ValueError("Key generation failed")

    monkeypatch.setattr(gateways, "generate_key_pair", fail_key_pair)

    with pytest.raises(ValueError, match="Key generation failed"):
        gateway.create_with_owner_workspace(
            email="user@example.com",
            name="User",
            interface_language="en-US",
            timezone="UTC",
            ip_address="127.0.0.1",
        )

    with sqlite_session_factory() as session:
        assert session.scalar(select(Account)) is None
        assert session.scalar(select(HumanInputContactIdentity)) is None
        assert session.scalar(select(Tenant)) is None
        assert session.scalar(select(TenantAccountJoin)) is None


def test_provisioning_rejects_equivalent_normalized_email(
    account_domain: AccountDomain,
    sqlite_session: Session,
) -> None:
    sqlite_session.add(
        Account(
            name="Existing User",
            email="u.ser+existing@gmail.com",
            normalized_email="user@gmail.com",
        )
    )
    sqlite_session.commit()
    gateway = account_domain.provisioning

    with pytest.raises(account_errors.AccountNormalizedEmailAlreadyInUseError):
        gateway.create_with_owner_workspace(
            email="user@googlemail.com",
            name="New User",
            interface_language="en-US",
            timezone="UTC",
            ip_address="127.0.0.1",
        )


@pytest.mark.parametrize("account_id", [None, "account-1"])
@pytest.mark.parametrize("registration_allowed", [False, True])
def test_email_code_gateway_sends_and_maps_shared_challenge_status(
    monkeypatch: pytest.MonkeyPatch, account_id: str | None, registration_allowed: bool
) -> None:
    limiter = FakeRateLimiter()
    task = FakeTask()
    created: list[tuple[str | None, str, str]] = []
    verified: list[tuple[str, str, str]] = []

    def create(*, account_id: str | None, email: str, code: str) -> str:
        created.append((account_id, email, code))
        return "challenge-token"

    def verify(*, email: str, code: str, token: str) -> EmailCodeLoginChallengeResult:
        verified.append((email, code, token))
        return EmailCodeLoginChallengeResult(status=EmailCodeLoginChallengeStatus.EMAIL_MISMATCH)

    monkeypatch.setattr(adapters.EmailCodeLoginChallengeStore, "create", create)
    monkeypatch.setattr(adapters.EmailCodeLoginChallengeStore, "verify", verify)
    monkeypatch.setattr(adapters, "send_email_code_login_mail_task", task)
    gateway = adapters.RedisEmailCodeGateway(rate_limiter=limiter)

    token = gateway.send(
        account_id=account_id,
        normalized_email="User@Example.COM",
        recipient_email="Historical@Example.COM",
        language="en-US",
        registration_allowed=registration_allowed,
    )

    assert token == "challenge-token"
    assert created[0][1] == "user@example.com"
    assert len(created[0][2]) == 6
    if account_id is not None or registration_allowed:
        assert task.calls[0]["to"] == "Historical@Example.COM"
    else:
        assert task.calls == []
    assert limiter.recorded == ["user@example.com"]
    assert (
        gateway.verify(normalized_email="User@Example.COM", code="123456", token="challenge-token")
        == EmailCodeChallengeStatus.EMAIL_MISMATCH
    )
    assert verified == [("user@example.com", "123456", "challenge-token")]


def test_console_email_code_request_enqueues_the_requested_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    task = FakeTask()
    gateway = adapters.RedisEmailCodeGateway(rate_limiter=FakeRateLimiter())
    dependencies = Dependencies()
    monkeypatch.setattr(adapters.EmailCodeLoginChallengeStore, "create", lambda **_kwargs: "challenge-token")
    monkeypatch.setattr(adapters, "send_email_code_login_mail_task", task)
    monkeypatch.setattr(dependencies.email_codes, "send", gateway.send)

    token = dependencies.service().send_email_code(
        EmailCodeSendCommand(email="user@example.com", language="ja-JP", turnstile_token=None, ip_address="127.0.0.1")
    )

    assert token == "challenge-token"
    assert len(task.calls) == 1
    assert task.calls[0]["language"] == "ja-JP"


def test_email_code_gateway_maps_challenge_store_outage(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def create(**_kwargs: object) -> str:
        raise EmailCodeLoginChallengeUnavailableError

    monkeypatch.setattr(adapters.EmailCodeLoginChallengeStore, "create", create)
    gateway = adapters.RedisEmailCodeGateway(rate_limiter=FakeRateLimiter())

    with caplog.at_level(logging.WARNING, logger=adapters.__name__):
        with pytest.raises(account_errors.EmailCodeLoginUnavailableError):
            gateway.send(
                account_id=None,
                normalized_email="user@example.com",
                recipient_email="user@example.com",
                language="en-US",
                registration_allowed=False,
            )

    record = caplog.records[-1]
    assert record.getMessage() == "Email-code challenge creation is unavailable"
    assert record.exc_info is not None


def test_email_code_gateway_logs_challenge_verification_outage(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def verify(**_kwargs: object) -> EmailCodeLoginChallengeResult:
        raise EmailCodeLoginChallengeUnavailableError

    monkeypatch.setattr(adapters.EmailCodeLoginChallengeStore, "verify", verify)
    gateway = adapters.RedisEmailCodeGateway(rate_limiter=FakeRateLimiter())

    with caplog.at_level(logging.WARNING, logger=adapters.__name__):
        with pytest.raises(account_errors.EmailCodeLoginUnavailableError):
            gateway.verify(normalized_email="user@example.com", code="123456", token="challenge-token")

    record = caplog.records[-1]
    assert record.getMessage() == "Email-code challenge verification is unavailable"
    assert record.exc_info is not None


def test_reset_password_gateway_uses_neutral_identity_values(monkeypatch: pytest.MonkeyPatch) -> None:
    limiter = FakeRateLimiter(time_window=60)
    existing_task = FakeTask()
    missing_task = FakeTask()
    token_calls: list[dict[str, object]] = []

    def generate_token(**kwargs: object) -> str:
        token_calls.append(kwargs)
        return "reset-token"

    monkeypatch.setattr(adapters.TokenManager, "generate_token", generate_token)
    monkeypatch.setattr(adapters, "send_reset_password_mail_task", existing_task)
    monkeypatch.setattr(adapters, "send_reset_password_mail_task_when_account_not_exist", missing_task)
    gateway = adapters.RedisResetPasswordEmailGateway(rate_limiter=limiter)

    result = gateway.send(
        account_id="account-1",
        email="user@example.com",
        language="en-US",
        registration_allowed=True,
    )

    assert result == "reset-token"
    assert token_calls[0]["account_id"] == "account-1"
    assert existing_task.calls[0]["to"] == "user@example.com"
    assert missing_task.calls == []
    assert limiter.recorded == ["user@example.com"]


def test_email_gateways_raise_framework_neutral_rate_limit_errors() -> None:
    with pytest.raises(account_errors.EmailCodeSendRateLimitError) as email_code_error:
        adapters.RedisEmailCodeGateway(rate_limiter=FakeRateLimiter(limited=True)).send(
            account_id=None,
            normalized_email="user@example.com",
            recipient_email="user@example.com",
            language="en-US",
            registration_allowed=False,
        )
    with pytest.raises(account_errors.ResetPasswordEmailRateLimitError) as reset_error:
        adapters.RedisResetPasswordEmailGateway(rate_limiter=FakeRateLimiter(limited=True, time_window=60)).send(
            account_id=None,
            email="user@example.com",
            language="en-US",
            registration_allowed=True,
        )

    assert email_code_error.value.retry_after_minutes == 5
    assert reset_error.value.retry_after_minutes == 1


@pytest.mark.parametrize("account_id", [None, "account-1"])
@pytest.mark.parametrize("failure_stage", ["token", "notification"])
def test_reset_password_gateway_releases_reservation_after_failure(
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
    account_id: str | None,
    failure_stage: str,
) -> None:
    redis, commands = redis_transport
    commands.return_value = 1
    limiter = RateLimiter(prefix="reset", max_attempts=1, time_window=60, redis_client=redis)
    gateway = adapters.RedisResetPasswordEmailGateway(rate_limiter=limiter)

    def generate_token(**_kwargs: object) -> str:
        if failure_stage == "token":
            raise RuntimeError("temporary failure")
        return "token"

    def queue_mail(**_kwargs: object) -> None:
        raise RuntimeError("temporary failure")

    monkeypatch.setattr(adapters.TokenManager, "generate_token", generate_token)
    monkeypatch.setattr(adapters.send_reset_password_mail_task, "delay", queue_mail)
    monkeypatch.setattr(adapters.send_reset_password_mail_task_when_account_not_exist, "delay", queue_mail)

    with pytest.raises(RuntimeError, match="temporary failure"):
        gateway.send(account_id=account_id, email="user@example.com", language="en-US", registration_allowed=True)

    assert commands.call_args_list[0].args[0] == "EVALSHA"
    assert commands.call_args_list[-1].args[:2] == ("ZREM", "reset:user@example.com")


class _OpenCapacity:
    def __init__(self) -> None:
        self.checked: list[tuple[str, str]] = []

    def acquire(self, workspace_id: str) -> AbstractContextManager[object]:
        self.checked.append((workspace_id, ""))
        return nullcontext()

    def can_join(self, workspace_id: str, account_id: str) -> bool:
        self.checked.append((workspace_id, account_id))
        return True


def _invited_world(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    *,
    password: bool,
    status: AccountStatus = AccountStatus.PENDING,
) -> tuple[Dependencies, AccountActivationService, str]:
    redis, commands = redis_transport
    commands.side_effect = RedisCommandEmulator()
    with sqlite_session_factory.begin() as session:
        account = Account(name="invitee", email="invitee@example.com", status=status)
        account.id = "account-1"
        if password:
            account.password = "hash"
            account.password_salt = "salt"
        workspace = Tenant(name="Workspace")
        workspace.id = "workspace-1"
        session.add_all([account, workspace])
    tokens = RedisInvitationTokenStore(redis=redis)
    token = tokens.create(
        InvitationToken(
            account_id="account-1",
            email="invitee@example.com",
            workspace_id="workspace-1",
            role="editor",
            requires_setup=status == AccountStatus.PENDING,
        )
    )
    activation_accounts = SQLAlchemyAccountActivationRepository(sqlite_session_factory)
    dependencies = Dependencies()
    dependencies.accounts = SQLAlchemyAccountRepository(sqlite_session_factory)  # type: ignore[assignment]
    dependencies.workspaces = WorkspaceRepository(sqlite_session_factory)  # type: ignore[assignment]
    quotas = _InvitationQuota()
    activation = AccountActivationService(
        tokens=tokens,
        accounts=activation_accounts,
        workspace_policy=DeploymentWorkspaceInvitePolicy(),
        eligibility=BillingAccountActivationEligibility(enabled=False),
        membership_cache=BillingWorkspaceMembershipCache(enabled=False),
        member_access_sync=RBACWorkspaceMemberAccessSync(enabled=False),
        capacity=_OpenCapacity(),
        invitation_admission=quotas,
    )
    dependencies.invitations = adapters.AccountActivationConsoleAuthInvitationGateway(  # type: ignore[assignment]
        tokens=tokens,
        accounts=activation_accounts,
        activation=activation,
        quotas=quotas,
    )
    return dependencies, activation, token


def _memberships(sqlite_session_factory: sessionmaker[Session]) -> list[tuple[str, TenantAccountRole, bool]]:
    with sqlite_session_factory() as session:
        return [(m.tenant_id, m.role, m.current) for m in session.scalars(select(TenantAccountJoin)).all()]


def test_invitation_gateway_resolves_the_invited_email(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    dependencies, _, token = _invited_world(sqlite_session_factory, redis_transport, password=False)

    invitation = dependencies.invitations.resolve(email="Invitee@Example.com", token=token)

    assert invitation is not None
    assert invitation.email == "invitee@example.com"
    assert dependencies.invitations.resolve(email="invitee@example.com", token="missing") is None


@pytest.mark.parametrize("method", ["password", "email-code"])
@pytest.mark.parametrize("status", [AccountStatus.PENDING, AccountStatus.UNINITIALIZED])
def test_sign_in_with_invitation_issues_a_session_and_joins_only_on_acceptance(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    method: str,
    status: AccountStatus,
) -> None:
    dependencies, activation, token = _invited_world(
        sqlite_session_factory, redis_transport, password=method == "password", status=status
    )
    dependencies.policies.workspace_creation_allowed = False
    service = dependencies.service(defer_workspace_creation=True)

    if method == "password":
        result = service.login_with_password(
            PasswordLoginCommand(
                email="invitee@example.com", password="password", invite_token=token, ip_address="127.0.0.1"
            )
        )
        assert result.workspace_found is None
        assert result.tokens is not None
    else:
        service.login_with_email_code(
            EmailCodeLoginCommand(
                email="invitee@example.com",
                code="123456",
                token="challenge-token",
                turnstile_token=None,
                language=None,
                timezone=None,
                ip_address="127.0.0.1",
                invite_token=token,
            )
        )

    assert dependencies.sessions.issued == ["account-1"]
    assert dependencies.workspaces_provisioning.account_ids == []
    assert _memberships(sqlite_session_factory) == []

    activation.activate(
        ActivationCommand(
            invitation=InvitationLookup(workspace_id=None, email=None, token=token),
            name="Invitee" if status == AccountStatus.PENDING else None,
            interface_language="en-US" if status == AccountStatus.PENDING else None,
            timezone="UTC" if status == AccountStatus.PENDING else None,
        ),
        authenticated_account_id="account-1",
    )

    assert _memberships(sqlite_session_factory) == [("workspace-1", TenantAccountRole.EDITOR, True)]
    with sqlite_session_factory() as session:
        account = session.get(Account, "account-1")
        assert account is not None
        assert account.status == AccountStatus.ACTIVE
        assert account.initialized_at is not None
        assert account.first_workspace_created_at is None
        assert account.name == ("Invitee" if status == AccountStatus.PENDING else "invitee")


@pytest.mark.parametrize("status", [AccountStatus.UNINITIALIZED, AccountStatus.ACTIVE, AccountStatus.BANNED])
def test_end_user_refresh_does_not_require_or_create_workspace(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    status: AccountStatus,
) -> None:
    account = _persist_account(sqlite_session)
    account.status = status
    sqlite_session.commit()
    gateway = adapters.SQLAlchemyAccountRefreshPreparationGateway(
        accounts=SQLAlchemyAccountRepository(sqlite_session_factory)
    )
    expected = RefreshAccountStatus.BANNED if status == AccountStatus.BANNED else RefreshAccountStatus.READY
    assert gateway.prepare(account.id, mode=LoginMode.END_USER) == expected
    assert sqlite_session.scalar(select(TenantAccountJoin)) is None


def test_end_user_email_login_creates_account_without_builder_resources(
    account_domain: AccountDomain,
    sqlite_session: Session,
) -> None:
    dependencies = Dependencies()
    dependencies.accounts = account_domain.repository  # type: ignore[assignment]
    dependencies.workspaces = account_domain.workspaces  # type: ignore[assignment]
    dependencies.accounts_provisioning = account_domain.accounts  # type: ignore[assignment]
    dependencies.policies.workspace_creation_allowed = False
    account_domain.policy.is_workspace_creation_allowed.return_value = False
    tokens = dependencies.service().login_with_email_code(
        EmailCodeLoginCommand(
            email="visitor@example.com",
            code="123456",
            token="verified-challenge",
            turnstile_token=None,
            language="en-US",
            timezone="UTC",
            ip_address="127.0.0.1",
            mode=LoginMode.END_USER,
        )
    )
    assert tokens.access_token == "access"
    account = sqlite_session.scalar(select(Account).where(Account.email == "visitor@example.com"))
    assert account is not None
    assert account.status == AccountStatus.UNINITIALIZED
    assert account.initialized_at is None
    assert sqlite_session.scalar(select(TenantAccountJoin)) is None
    assert sqlite_session.scalar(select(Tenant)) is None
    account_domain.policy.try_join_default_workspace.assert_not_called()


def test_cloud_password_login_recovers_uninitialized_account_already_in_workspace(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    dependencies, _, _ = _invited_world(
        sqlite_session_factory,
        redis_transport,
        password=True,
        status=AccountStatus.UNINITIALIZED,
    )
    with sqlite_session_factory.begin() as session:
        session.add(TenantAccountJoin(tenant_id="workspace-1", account_id="account-1", role=TenantAccountRole.NORMAL))

    result = dependencies.service(defer_workspace_creation=True).login_with_password(
        PasswordLoginCommand(
            email="invitee@example.com",
            password="password",
            invite_token=None,
            ip_address="127.0.0.1",
        )
    )

    assert result.workspace_found is True
    assert result.tokens is not None
    assert dependencies.workspaces_provisioning.account_ids == []
    with sqlite_session_factory() as session:
        account = session.get(Account, "account-1")
        assert account is not None
        assert account.status == AccountStatus.ACTIVE
        assert account.initialized_at is not None
