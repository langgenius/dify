from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import MultipleResultsFound
from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from models.account import (
    Account,
    AccountIntegrate,
    AccountStatus,
    InvitationCode,
    InvitationCodeStatus,
    Tenant,
    TenantAccountJoin,
    TenantAccountRole,
    TenantStatus,
)
from models.model import UploadFile
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.account_integration_repository import SQLAlchemyAccountIntegrationRepository
from services.account_email import normalize_email
from services.account_errors import AvatarFileNotFoundError
from services.entities.account_entities import (
    AccountEmailResetStatus,
    AccountInitialization,
    AccountPasswordDigest,
    AccountProfileChanges,
)
from services.entities.account_login_entities import (
    AccountSessionPreparation,
    PasswordLoginCompletion,
)
from tests.helpers.unit.model_factories import make_upload_file

_AVATAR_ID = "550e8400-e29b-41d4-a716-446655440000"


def _persist_account(session: Session) -> Account:
    account = Account(
        name="Original", email="account@example.com", normalized_email=normalize_email("account@example.com")
    )
    account.id = "account-1"
    account.interface_language = "en-US"
    account.interface_theme = "light"
    account.timezone = "UTC"
    session.add(account)
    session.commit()
    return account


@pytest.mark.parametrize(
    ("workspace_status", "role", "identity_exists"),
    [
        (TenantStatus.NORMAL, TenantAccountRole.OWNER, True),
        (TenantStatus.ARCHIVE, TenantAccountRole.OWNER, False),
        (TenantStatus.NORMAL, TenantAccountRole.ADMIN, False),
    ],
)
def test_workspace_identity_requires_an_active_owner_membership(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    workspace_status: TenantStatus,
    role: TenantAccountRole,
    identity_exists: bool,
) -> None:
    account = _persist_account(sqlite_session)
    workspace = Tenant(name="Workspace", status=workspace_status)
    workspace.id = "workspace-1"
    sqlite_session.add_all(
        [
            workspace,
            TenantAccountJoin(tenant_id=workspace.id, account_id=account.id, role=role),
        ]
    )
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    identity = repository.get_workspace_identity(account.id, workspace.id)

    assert (identity is not None) is identity_exists
    if identity is not None:
        assert identity.current_tenant_id == workspace.id
        assert identity.role == TenantAccountRole.OWNER


@pytest.mark.parametrize("role", [None, TenantAccountRole.NORMAL, TenantAccountRole.OWNER])
@pytest.mark.parametrize("status", [TenantStatus.NORMAL, TenantStatus.ARCHIVE])
def test_profile_flags_are_scoped_to_existing_memberships(
    sqlite_session_factory: sessionmaker[Session], role: TenantAccountRole | None, status: TenantStatus
) -> None:
    origin = datetime(2020, 1, 1)
    with sqlite_session_factory.begin() as session:
        account = Account(name="User", email="user@example.com", first_workspace_created_at=origin)
        other = Account(name="Other", email="other@example.com")
        tenant = Tenant(name="Team", status=status)
        foreign = Tenant(name="Foreign")
        session.add_all([account, other, tenant, foreign])
        session.add(TenantAccountJoin(account_id=other.id, tenant_id=foreign.id, role=TenantAccountRole.OWNER))
        if role is not None:
            session.add(TenantAccountJoin(account_id=account.id, tenant_id=tenant.id, role=role))
        account_id = account.id

    profile = SQLAlchemyAccountRepository(sqlite_session_factory).get_profile(account_id)

    assert profile is not None
    assert profile.has_owned_tenant is (role == TenantAccountRole.OWNER)
    assert profile.has_tenant is (role is not None)
    assert profile.first_workspace_created_at == origin


def test_profile_ignores_dangling_memberships(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        account = Account(name="User", email="user@example.com")
        session.add(account)
        session.add(TenantAccountJoin(account_id=account.id, tenant_id="missing", role=TenantAccountRole.OWNER))
        account_id = account.id

    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    profile = repository.get_profile(account_id)

    assert profile is not None
    assert profile.has_owned_tenant is False
    assert profile.has_tenant is False
    assert repository.get_profile("missing") is None


@pytest.mark.parametrize("status", [AccountStatus.ACTIVE, AccountStatus.UNINITIALIZED])
def test_end_user_handoffs_preserve_earliest_time_for_only_the_verified_account(
    sqlite_session_factory: sessionmaker[Session], status: AccountStatus
) -> None:
    with sqlite_session_factory.begin() as session:
        account = Account(name="User", email="user@example.com", status=status)
        other = Account(name="Other", email="other@example.com")
        session.add_all([account, other])
        account_id, other_id = account.id, other.id

    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    start = datetime(2026, 11, 24, 10, tzinfo=UTC)
    earlier = start - timedelta(minutes=1)
    for event, expected in (
        (start, start),
        (start + timedelta(minutes=1), start),
        (earlier, earlier),
        (earlier, earlier),
    ):
        repository.record_end_user_handoff(account_id, occurred_at=event)
        with sqlite_session_factory() as session:
            account = session.get_one(Account, account_id)
            assert account.be_end_user_at == expected.replace(tzinfo=None)
            assert account.status == status
            assert account.first_workspace_created_at is None
            assert session.get_one(Account, other_id).be_end_user_at is None


def test_update_profile_persists_multiple_fields(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session)
    sqlite_session.add(
        make_upload_file(
            file_id=_AVATAR_ID,
            name="avatar.png",
            extension="png",
            mime_type="image/png",
        )
    )
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    result = repository.update_profile(
        "account-1",
        AccountProfileChanges(
            name="Updated",
            avatar="{550E8400-E29B-41D4-A716-446655440000}",
            interface_language="zh-Hans",
            interface_theme="dark",
            timezone="Asia/Shanghai",
        ),
    )

    assert result is not None
    assert result.name == "Updated"
    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.name == "Updated"
    assert persisted.avatar == _AVATAR_ID
    assert persisted.interface_language == "zh-Hans"
    assert persisted.interface_theme == "dark"
    assert persisted.timezone == "Asia/Shanghai"


@pytest.mark.parametrize(
    ("avatar", "upload_file"),
    [
        pytest.param("not-a-uuid", None, id="malformed"),
        pytest.param(_AVATAR_ID, None, id="missing"),
        pytest.param(
            _AVATAR_ID,
            make_upload_file(file_id=_AVATAR_ID, created_by="account-2"),
            id="unowned",
        ),
        pytest.param(
            _AVATAR_ID,
            make_upload_file(file_id=_AVATAR_ID, created_by_role=CreatorUserRole.END_USER),
            id="wrong-creator-role",
        ),
        pytest.param(
            _AVATAR_ID,
            make_upload_file(
                file_id=_AVATAR_ID,
                name="notes.txt",
                extension="txt",
                mime_type="text/plain",
            ),
            id="non-image",
        ),
        pytest.param(
            _AVATAR_ID,
            make_upload_file(file_id=_AVATAR_ID, name="avatar.webp", extension="webp", mime_type="image/png"),
            id="legacy-crop",
        ),
    ],
)
def test_update_profile_rejects_invalid_avatar_without_writes(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    avatar: str,
    upload_file: UploadFile | None,
) -> None:
    _persist_account(sqlite_session)
    if upload_file is not None:
        sqlite_session.add(upload_file)
        sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    with pytest.raises(AvatarFileNotFoundError):
        repository.update_profile("account-1", AccountProfileChanges(name="Should Roll Back", avatar=avatar))

    sqlite_session.expire_all()
    persisted = sqlite_session.get_one(Account, "account-1")
    assert persisted.name == "Original"
    assert persisted.avatar is None


@pytest.mark.parametrize(
    "avatar",
    ["", "http://cdn.example.com/avatar.png", "https://cdn.example.com/avatar.png"],
)
def test_update_profile_preserves_supported_avatar_compatibility(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    avatar: str,
) -> None:
    _persist_account(sqlite_session)
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    result = repository.update_profile("account-1", AccountProfileChanges(avatar=avatar))

    assert result is not None
    assert result.avatar == avatar
    sqlite_session.expire_all()
    assert sqlite_session.get_one(Account, "account-1").avatar == avatar


def test_update_profile_rolls_back_on_error(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _persist_account(sqlite_session)
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    def fail_to_create_snapshot(_account: Account) -> None:
        raise RuntimeError("abort update")

    monkeypatch.setattr(SQLAlchemyAccountRepository, "_to_snapshot", staticmethod(fail_to_create_snapshot))

    with pytest.raises(RuntimeError, match="abort update"):
        repository.update_profile(
            "account-1",
            AccountProfileChanges(name="Should Roll Back"),
        )

    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.name == "Original"


def test_account_repository_updates_password(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session)
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    digest = AccountPasswordDigest(password_hash="new-hash", password_salt="new-salt")

    credentials = repository.get_credentials("account-1")
    result = repository.update_password("account-1", digest)

    assert credentials is not None
    assert credentials.password_hash is None
    assert result is not None
    assert result.is_password_set is True
    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.password == "new-hash"
    assert persisted.password_salt == "new-salt"


@pytest.mark.parametrize(
    ("stored_email", "email"),
    [
        ("account@example.com", "account@example.com"),
        ("account@example.com", "Account@Example.com"),
        ("Account@Example.com", "account@example.com"),
        ("Account@Example.com", "ACCOUNT@EXAMPLE.COM"),
        ("first.last@gmail.com", "firstlast+login@googlemail.com"),
    ],
)
def test_account_repository_finds_authentication_snapshot_with_normalized_fallback(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    stored_email: str,
    email: str,
) -> None:
    account = Account(name="Original", email=stored_email, normalized_email=normalize_email(stored_email))
    account.id = "account-1"
    account.password = "stored-hash"
    account.password_salt = "stored-salt"
    sqlite_session.add(account)
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    result = repository.find_for_authentication(email)

    assert result is not None
    assert result.id == "account-1"
    assert result.email == stored_email
    assert result.status == "active"
    assert result.password_hash == "stored-hash"
    assert result.password_salt == "stored-salt"


@pytest.mark.parametrize(
    ("email", "expected_account_id"),
    [
        ("Account@example.com", "older"),
        ("account@example.com", "newer"),
        ("ACCOUNT@EXAMPLE.COM", "older"),
    ],
)
# spec: account-email-identity/exact-address-wins-then-the-oldest-equivalent-account
def test_account_repository_prefers_exact_authentication_match_then_oldest_normalized_account(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    email: str,
    expected_account_id: str,
) -> None:
    older = Account(name="Older", email="Account@example.com", normalized_email="account@example.com")
    older.id = "older"
    older.created_at = datetime(2026, 9, 1)
    newer = Account(name="Newer", email="account@example.com", normalized_email="account@example.com")
    newer.id = "newer"
    newer.created_at = datetime(2026, 9, 2)
    sqlite_session.add_all([newer, older])
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    result = repository.find_for_authentication(email)

    assert result is not None
    assert result.id == expected_account_id


def test_account_repository_rejects_duplicate_exact_authentication_emails(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session)
    sqlite_session.add(Account(name="Duplicate", email="account@example.com"))
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    with pytest.raises(MultipleResultsFound):
        repository.find_for_authentication("account@example.com")


def test_account_repository_returns_none_for_missing_authentication_account(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    assert repository.find_for_authentication("missing@example.com") is None


def test_account_repository_returns_exact_then_lowercase_login_candidates(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    lowercase_account = _persist_account(sqlite_session)
    lowercase_account.password = "lowercase-hash"
    lowercase_account.password_salt = "lowercase-salt"
    mixed_case_account = Account(name="Mixed", email="Account@example.com")
    mixed_case_account.id = "account-2"
    mixed_case_account.password = "mixed-case-hash"
    mixed_case_account.password_salt = "mixed-case-salt"
    sqlite_session.add(mixed_case_account)
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    candidates = repository.list_for_login("Account@example.com")

    assert [candidate.id for candidate in candidates] == ["account-2", "account-1"]
    assert [candidate.email for candidate in candidates] == ["Account@example.com", "account@example.com"]
    assert [candidate.password_hash for candidate in candidates] == ["mixed-case-hash", "lowercase-hash"]


def test_account_repository_sets_invitation_login_password(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    account = _persist_account(sqlite_session)
    account.status = AccountStatus.PENDING
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    initialized_at = datetime(2026, 8, 24, 12, 0, 0)

    updated = repository.complete_password_login(
        PasswordLoginCompletion(
            account_id="account-1",
            password=AccountPasswordDigest(password_hash="login-hash", password_salt="login-salt"),
            activate_pending_account=True,
            initialized_at=initialized_at,
        )
    )

    assert updated is True
    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.password == "login-hash"
    assert persisted.password_salt == "login-salt"
    assert persisted.status == AccountStatus.ACTIVE
    assert persisted.initialized_at == initialized_at


def test_account_repository_prepares_login_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    account = _persist_account(sqlite_session)
    account.status = AccountStatus.PENDING
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    logged_in_at = datetime(2026, 8, 24, 13, 0, 0)

    prepared = repository.prepare_session(
        "account-1",
        AccountSessionPreparation(
            logged_in_at=logged_in_at,
            ip_address="203.0.113.10",
            activate_pending_account=True,
        ),
    )

    assert prepared is True
    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.last_login_at == logged_in_at
    assert persisted.last_login_ip == "203.0.113.10"
    assert persisted.status == AccountStatus.ACTIVE


@pytest.mark.parametrize("activate_uninitialized", [False, True])
def test_account_repository_prepare_session_activates_uninitialized_only_when_requested(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    activate_uninitialized: bool,
) -> None:
    account = _persist_account(sqlite_session)
    account.status = AccountStatus.UNINITIALIZED
    account.initialized_at = None
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    logged_in_at = datetime(2026, 8, 24, 13, 0, 0)

    prepared = repository.prepare_session(
        "account-1",
        AccountSessionPreparation(
            logged_in_at=logged_in_at,
            ip_address="203.0.113.10",
            activate_pending_account=False,
            activate_uninitialized_account=activate_uninitialized,
        ),
    )

    assert prepared is True
    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.last_login_at == logged_in_at
    assert persisted.status == (AccountStatus.ACTIVE if activate_uninitialized else AccountStatus.UNINITIALIZED)
    assert persisted.initialized_at == (logged_in_at if activate_uninitialized else None)


def test_account_repository_prepare_session_preserves_existing_initialized_at_for_active_account(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    original_initialized_at = datetime(2026, 1, 15, 9, 0, 0)
    account = _persist_account(sqlite_session)
    account.status = AccountStatus.ACTIVE
    account.initialized_at = original_initialized_at
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    logged_in_at = datetime(2026, 8, 24, 13, 0, 0)

    prepared = repository.prepare_session(
        "account-1",
        AccountSessionPreparation(
            logged_in_at=logged_in_at,
            ip_address="203.0.113.10",
            activate_pending_account=False,
            activate_uninitialized_account=True,
        ),
    )

    assert prepared is True
    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.last_login_at == logged_in_at
    assert persisted.status == AccountStatus.ACTIVE
    assert persisted.initialized_at == original_initialized_at


def test_account_repository_finds_email_with_lowercase_fallback(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session)
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    account = repository.find_by_email("Account@Example.com")

    assert account is not None
    assert account.id == "account-1"
    assert account.email == "account@example.com"


def test_account_repository_finds_mixed_case_sso_email_from_lowercase_input(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Workspace invitations must resolve the original casing of an SSO identity (CUS-1658)."""
    account = Account(name="SSO User", email="User@Example.com", normalized_email=normalize_email("User@Example.com"))
    sqlite_session.add(account)
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    result = repository.find_by_email("user@example.com")

    assert result is not None
    assert result.id == account.id


@pytest.mark.parametrize(
    ("email", "expected_name"),
    [("USER@EXAMPLE.COM", "Older"), ("user@example.com", "Newer")],
)
# spec: account-email-identity/exact-address-wins-then-the-oldest-equivalent-account
def test_account_repository_prefers_exact_email_then_oldest_normalized_match(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    email: str,
    expected_name: str,
) -> None:
    newer = Account(name="Newer", email="user@example.com", normalized_email=normalize_email("user@example.com"))
    newer.created_at = datetime(2026, 9, 2)
    older = Account(name="Older", email="User@Example.com", normalized_email=normalize_email("User@Example.com"))
    older.created_at = datetime(2026, 9, 1)
    sqlite_session.add_all([newer, older])
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    result = repository.find_by_email(email)

    assert result is not None
    assert result.name == expected_name


def test_account_repositories_resolve_oauth_identity_and_email_fallback(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session)
    sqlite_session.add(
        AccountIntegrate(
            account_id="account-1",
            provider="github",
            open_id="github-user",
            encrypted_token="",
        )
    )
    sqlite_session.commit()
    account_repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    integration_repository = SQLAlchemyAccountIntegrationRepository(sqlite_session_factory)

    oauth_account_id = integration_repository.find_account_id(provider="github", open_id="github-user")
    oauth_account = account_repository.get(oauth_account_id) if oauth_account_id is not None else None
    email_account = account_repository.find_by_email("ACCOUNT@Example.com")

    assert oauth_account is not None
    assert oauth_account.id == "account-1"
    assert email_account is not None
    assert email_account.id == "account-1"


def test_account_repository_activates_only_pending_account(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    account = _persist_account(sqlite_session)
    account.status = AccountStatus.PENDING
    sqlite_session.commit()
    initialized_at = datetime(2026, 8, 24, 12, 0)
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    repository.activate_pending("account-1", initialized_at=initialized_at)

    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.status == AccountStatus.ACTIVE
    assert persisted.initialized_at == initialized_at


@pytest.mark.parametrize(
    ("initial_status", "expected_status"),
    [
        (AccountStatus.UNINITIALIZED, AccountStatus.ACTIVE),
        (AccountStatus.PENDING, AccountStatus.PENDING),
        (AccountStatus.BANNED, AccountStatus.BANNED),
    ],
)
def test_account_repository_activates_only_uninitialized_account(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    initial_status: AccountStatus,
    expected_status: AccountStatus,
) -> None:
    account = _persist_account(sqlite_session)
    account.status = initial_status
    account.initialized_at = None
    sqlite_session.commit()
    initialized_at = datetime(2026, 8, 24, 12, 0)
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    repository.activate_uninitialized("account-1", initialized_at=initialized_at)

    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.status == expected_status
    assert persisted.initialized_at == (initialized_at if initial_status == AccountStatus.UNINITIALIZED else None)


def test_account_repository_fails_closed_for_duplicate_email(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sqlite_session.add_all(
        [
            Account(name="First", email="duplicate@example.com"),
            Account(name="Second", email="duplicate@example.com"),
        ]
    )
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    with pytest.raises(MultipleResultsFound):
        repository.find_by_email("duplicate@example.com")


def test_account_integration_repository_lists_integrations(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session)
    sqlite_session.add(
        AccountIntegrate(
            account_id="account-1",
            provider="github",
            open_id="github-user",
            encrypted_token="encrypted-token",
        )
    )
    sqlite_session.commit()
    repository = SQLAlchemyAccountIntegrationRepository(sqlite_session_factory)

    integrations = repository.list_for_account("account-1")

    assert len(integrations) == 1
    assert integrations[0].provider == "github"


def test_account_integration_repository_upserts_provider_binding(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session)
    repository = SQLAlchemyAccountIntegrationRepository(sqlite_session_factory)

    repository.link("account-1", provider="github", open_id="first-user")
    repository.link("account-1", provider="github", open_id="second-user")

    sqlite_session.expire_all()
    integrations = list(sqlite_session.query(AccountIntegrate).all())
    assert len(integrations) == 1
    assert integrations[0].account_id == "account-1"
    assert integrations[0].provider == "github"
    assert integrations[0].open_id == "second-user"


def test_account_repository_initializes_account_and_consumes_invitation_atomically(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    account = _persist_account(sqlite_session)
    account.status = AccountStatus.UNINITIALIZED
    invitation = InvitationCode(batch="batch-1", code="invite-1")
    sqlite_session.add_all([account, invitation])
    sqlite_session.commit()
    initialized_at = datetime(2026, 8, 10, 12, 0)
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    result = repository.initialize(
        "account-1",
        AccountInitialization(
            interface_language="zh-Hans",
            interface_theme="light",
            timezone="Asia/Shanghai",
            initialized_at=initialized_at,
        ),
        invitation_code="invite-1",
        workspace_id="workspace-1",
    )

    assert result.account is not None
    assert result.account.status == "active"
    sqlite_session.expire_all()
    persisted_account = sqlite_session.get(Account, "account-1")
    persisted_invitation = sqlite_session.get(InvitationCode, invitation.id)
    assert persisted_account is not None
    assert persisted_account.status == AccountStatus.ACTIVE
    assert persisted_account.interface_language == "zh-Hans"
    assert persisted_account.timezone == "Asia/Shanghai"
    assert persisted_account.initialized_at == initialized_at
    assert persisted_invitation is not None
    assert persisted_invitation.status == InvitationCodeStatus.USED
    assert persisted_invitation.used_by_account_id == "account-1"
    assert persisted_invitation.used_by_tenant_id == "workspace-1"


def test_account_repository_updates_email_and_removes_integrations_atomically(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session)
    integration = AccountIntegrate(
        account_id="account-1",
        provider="google",
        open_id="google-user",
        encrypted_token="encrypted-token",
    )
    sqlite_session.add(integration)
    sqlite_session.commit()
    integration_id = integration.id
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    assert repository.email_in_use("new@example.com", account_id="account-1") is False
    result = repository.reset_email(
        "account-1",
        expected_old_email="account@example.com",
        new_email="new@example.com",
    )

    assert result.account is not None
    assert result.account.email == "new@example.com"
    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.email == "new@example.com"
    assert persisted.normalized_email == "new@example.com"
    assert sqlite_session.get(AccountIntegrate, integration_id) is None


def test_has_active_email_is_case_insensitive_and_excludes_inactive_accounts(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    active = Account(name="Active", email="Active@Example.com", status=AccountStatus.ACTIVE)
    banned = Account(name="Banned", email="banned@example.com", status=AccountStatus.BANNED)
    sqlite_session.add_all([active, banned])
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    assert repository.has_active_email(" active@example.COM ") is True
    assert repository.has_active_email("banned@example.com") is False
    assert repository.has_active_email("") is False


def _persist_other_account(session: Session, email: str, *, normalized: bool = True) -> None:
    other = Account(name="Other", email=email, normalized_email=normalize_email(email) if normalized else None)
    other.id = "account-2"
    session.add(other)
    session.commit()


@pytest.mark.parametrize(
    ("other_email", "normalized", "new_email"),
    [
        ("taken@example.com", True, "taken@example.com"),
        ("john.doe@gmail.com", True, "johndoe+work@gmail.com"),
        ("L231532@example.com", False, "l231532@example.com"),
    ],
)
# spec: account-email-identity/address-equivalent-to-another-account-is-refused
def test_email_change_rejects_address_held_by_another_account(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    other_email: str,
    normalized: bool,
    new_email: str,
) -> None:
    _persist_account(sqlite_session)
    _persist_other_account(sqlite_session, other_email, normalized=normalized)
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    assert repository.email_in_use(new_email, account_id="account-1") is True
    result = repository.reset_email("account-1", expected_old_email="account@example.com", new_email=new_email)

    assert result.status == AccountEmailResetStatus.EMAIL_IN_USE
    sqlite_session.expire_all()
    persisted = sqlite_session.get(Account, "account-1")
    assert persisted is not None
    assert persisted.email == "account@example.com"


# spec: account-email-identity/own-provider-alias-is-allowed
def test_email_change_allows_own_provider_alias(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    account = Account(name="Gmail", email="john.doe@gmail.com", normalized_email=normalize_email("john.doe@gmail.com"))
    account.id = "account-1"
    sqlite_session.add(account)
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    assert repository.email_in_use("johndoe+new@gmail.com", account_id="account-1") is False
    result = repository.reset_email(
        "account-1", expected_old_email="john.doe@gmail.com", new_email="johndoe+new@gmail.com"
    )

    assert result.status == AccountEmailResetStatus.UPDATED


@pytest.mark.parametrize("stored_email", ["account@example.com", "Account@Example.com"])
# spec: account-email-identity/current-address-is-refused-and-linked-sign-ins-are-kept
def test_email_change_rejects_own_current_address_and_keeps_integrations(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], stored_email: str
) -> None:
    account = _persist_account(sqlite_session)
    account.email = stored_email
    sqlite_session.add(
        AccountIntegrate(
            account_id="account-1", provider="google", open_id="google-user", encrypted_token="encrypted-token"
        )
    )
    sqlite_session.commit()
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)

    assert repository.email_in_use("account@example.com", account_id="account-1") is True
    result = repository.reset_email("account-1", expected_old_email=stored_email, new_email="account@example.com")

    assert result.status == AccountEmailResetStatus.EMAIL_IN_USE
    sqlite_session.expire_all()
    assert sqlite_session.query(AccountIntegrate).filter_by(account_id="account-1").count() == 1


def test_prepare_session_and_activate_uninitialized_recover_uninitialized_accounts(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    login_time = datetime(2026, 12, 22, 10, 0, 0)
    with sqlite_session_factory.begin() as session:
        session_account = Account(
            name="Session",
            email="session@example.com",
            status=AccountStatus.UNINITIALIZED,
            initialized_at=None,
            first_workspace_created_at=None,
        )
        session_account.id = "uninit-session"
        oauth_account = Account(
            name="OAuth",
            email="oauth@example.com",
            status=AccountStatus.UNINITIALIZED,
            initialized_at=None,
            first_workspace_created_at=None,
        )
        oauth_account.id = "uninit-oauth"
        pending_account = Account(
            name="Pending",
            email="pending@example.com",
            status=AccountStatus.PENDING,
            initialized_at=None,
            first_workspace_created_at=None,
        )
        pending_account.id = "pending-only"
        session.add_all([session_account, oauth_account, pending_account])

    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    assert repository.prepare_session(
        "uninit-session",
        AccountSessionPreparation(
            logged_in_at=login_time,
            ip_address="203.0.113.10",
            activate_pending_account=False,
            activate_uninitialized_account=True,
        ),
    )
    repository.activate_uninitialized("uninit-oauth", initialized_at=login_time)
    repository.activate_uninitialized("pending-only", initialized_at=login_time)

    with sqlite_session_factory() as session:
        recovered_session = session.get_one(Account, "uninit-session")
        assert recovered_session.status == AccountStatus.ACTIVE
        assert recovered_session.initialized_at == login_time
        assert recovered_session.first_workspace_created_at is None

        recovered_oauth = session.get_one(Account, "uninit-oauth")
        assert recovered_oauth.status == AccountStatus.ACTIVE
        assert recovered_oauth.initialized_at == login_time
        assert recovered_oauth.first_workspace_created_at is None

        unchanged_pending = session.get_one(Account, "pending-only")
        assert unchanged_pending.status == AccountStatus.PENDING
        assert unchanged_pending.initialized_at is None
