"""Managed account use cases over the real SQLAlchemy store and an in-process email identity lock."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from constants.languages import language_timezone_mapping, languages
from domain.accounts.account_status import ManagedStatusTarget
from libs.helper import email as validate_email
from libs.helper import timezone as validate_timezone
from libs.password import compare_password
from models.account import Account, AccountIntegrate, AccountStatus, TenantAccountJoin, TenantAccountRole
from models.model import App
from repositories.account.repository import SQLAlchemyAccountRepository
from services.account.managed_service import (
    GeneratedPassword,
    ManagedAccountChanges,
    ManagedAccountProvision,
    ManagedAccountService,
    ManagedInitialStatus,
    NoPassword,
    SuppliedPassword,
)
from services.account_email import normalize_email
from services.account_errors import (
    AccountBannedError,
    AccountClosedError,
    AccountEmailAlreadyInUseError,
    AccountIsWorkspaceOwnerError,
    AccountNotFoundError,
    AccountStatusTransitionError,
    InvalidAccountPasswordError,
    InvalidManagedAccountFieldError,
)
from services.account_password_hasher import DefaultAccountPasswordGenerator, DefaultAccountPasswordHasher
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant

NOW = datetime(2026, 12, 17, 9, 30)
NO_PASSWORD = NoPassword()


def _days_ago(days: int) -> datetime:
    return NOW - timedelta(days=days)


class RecordedLoginFailures:
    def __init__(self) -> None:
        self.cleared: list[str] = []

    def reset_login_failures(self, email: str) -> None:
        self.cleared.append(email)


class ManagedWorld:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self.sessions = session_factory
        self.login_failures = RecordedLoginFailures()
        self.service = ManagedAccountService(
            accounts=SQLAlchemyAccountRepository(session_factory),
            passwords=DefaultAccountPasswordHasher(),
            password_generator=DefaultAccountPasswordGenerator(),
            login_failures=self.login_failures,
            supported_languages=languages,
            default_timezones=language_timezone_mapping,
            validate_email=validate_email,
            validate_timezone=validate_timezone,
            now=lambda: NOW,
        )

    def add(self, account: Account, *, created_at: datetime | None = None, normalized: bool = True) -> Account:
        with self.sessions.begin() as session:
            session.add(account)
            session.flush()
            account.normalized_email = normalize_email(account.email) if normalized else None
            if created_at is not None:
                account.created_at = created_at
        return account

    def stored(self, account_id: str) -> Account:
        with self.sessions() as session:
            account = session.get(Account, account_id)
            assert account is not None
            session.expunge(account)
            return account

    def provision(
        self,
        email: str,
        *,
        name: str = "Ada",
        password: SuppliedPassword | NoPassword = NO_PASSWORD,
        interface_language: str | None = None,
        timezone: str | None = None,
    ) -> str:
        provision = ManagedAccountProvision(
            email=email,
            name=name,
            password=password,
            status=ManagedInitialStatus.ACTIVE,
            interface_language=interface_language,
            timezone=timezone,
        )
        return self.service.provision(provision).account.id


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> ManagedWorld:
    return ManagedWorld(sqlite_session_factory)


# spec: account-email-identity/ee-accounts-written-by-dify-enterprise-are-found-by-equivalent-addresses
def test_provisioned_account_is_initialized_with_dify_defaults(world: ManagedWorld) -> None:
    result = world.service.provision(
        ManagedAccountProvision(
            email="First.Last+sso@googlemail.com",
            name="  Ada Lovelace  ",
            password=NoPassword(),
            status=ManagedInitialStatus.PENDING,
            interface_language=None,
            timezone=None,
        )
    )

    stored = world.stored(result.account.id)
    assert (stored.name, stored.status, stored.normalized_email) == (
        "Ada Lovelace",
        AccountStatus.PENDING,
        "firstlast@gmail.com",
    )
    assert stored.interface_language == languages[0]
    assert stored.timezone == language_timezone_mapping[languages[0]]
    assert stored.initialized_at == NOW
    assert stored.password is None
    assert stored.last_login_at is None
    assert result.generated_password is None
    assert world.service.resolve("firstlast@gmail.com").id == result.account.id


@pytest.mark.parametrize("reveal", [True, False])
# spec: account-email-identity/ee-a-generated-password-is-returned-only-when-asked
def test_generated_password_is_stored_hashed_and_returned_only_when_asked(world: ManagedWorld, reveal: bool) -> None:
    result = world.service.provision(
        ManagedAccountProvision(
            email="ada@example.com",
            name="Ada",
            password=GeneratedPassword(reveal=reveal),
            status=ManagedInitialStatus.ACTIVE,
            interface_language="en-US",
            timezone="UTC",
        )
    )

    stored = world.stored(result.account.id)
    assert stored.password is not None
    assert stored.password_salt is not None
    if reveal:
        assert result.generated_password is not None
        assert compare_password(result.generated_password, stored.password, stored.password_salt)
    else:
        assert result.generated_password is None


@pytest.mark.parametrize(
    ("email", "name", "interface_language", "timezone", "field"),
    [
        ("not-an-email", "Ada", None, None, "email"),
        ("ada@example.com", "   ", None, None, "name"),
        ("ada@example.com", "x" * 256, None, None, "name"),
        ("ada@example.com", "Ada", "xx-XX", None, "interface_language"),
        ("ada@example.com", "Ada", None, "Mars/Olympus_Mons", "timezone"),
    ],
)
def test_invalid_fields_are_refused_without_writing(
    world: ManagedWorld, email: str, name: str, interface_language: str | None, timezone: str | None, field: str
) -> None:
    with pytest.raises(InvalidManagedAccountFieldError) as raised:
        world.provision(email, name=name, interface_language=interface_language, timezone=timezone)
    assert raised.value.field == field
    with world.sessions() as session:
        assert session.scalar(select(Account.id)) is None


def test_supplied_password_follows_the_password_policy(world: ManagedWorld) -> None:
    with pytest.raises(InvalidAccountPasswordError):
        world.provision("ada@example.com", password=SuppliedPassword("short"))


@pytest.mark.parametrize(
    ("existing", "normalized", "requested"),
    [
        ("ada@example.com", True, "ada@example.com"),
        ("john.doe@gmail.com", True, "JohnDoe+sso@googlemail.com"),
        ("Ada@Example.com", False, "ada@example.com"),
    ],
)
# spec: account-email-identity/ee-creating-an-account-with-an-address-in-use-is-refused
def test_creation_with_an_address_in_use_is_refused(
    world: ManagedWorld, existing: str, normalized: bool, requested: str
) -> None:
    world.add(make_account(email=existing), normalized=normalized)

    with pytest.raises(AccountEmailAlreadyInUseError):
        world.provision(requested)


@pytest.mark.parametrize(
    ("new_email", "integrations_kept"),
    [("ADA@example.com", True), ("ada.lovelace@example.com", False)],
)
# spec: account-email-identity/ee-changing-an-email-beyond-letter-case-drops-linked-sign-ins
def test_email_change_beyond_letter_case_drops_linked_sign_ins(
    world: ManagedWorld, new_email: str, integrations_kept: bool
) -> None:
    world.add(make_account(email="ada@example.com"))
    with world.sessions.begin() as session:
        session.add(AccountIntegrate(account_id="account-1", provider="github", open_id="1", encrypted_token=""))

    change = world.service.apply_changes("account-1", ManagedAccountChanges(email=new_email))

    assert change.account.email == new_email
    assert world.stored("account-1").normalized_email == normalize_email(new_email)
    with world.sessions() as session:
        linked = session.scalars(select(AccountIntegrate.id).where(AccountIntegrate.account_id == "account-1")).all()
    assert bool(linked) is integrations_kept


# spec: account-email-identity/ee-creating-an-account-with-an-address-in-use-is-refused
def test_letter_case_change_onto_a_legacy_duplicate_is_refused(world: ManagedWorld) -> None:
    world.add(make_account(email="Ada@Example.com"), normalized=False)
    world.add(make_account(account_id="account-2", email="ADA@example.com"), normalized=False)

    with pytest.raises(AccountEmailAlreadyInUseError):
        world.service.apply_changes("account-1", ManagedAccountChanges(email="ADA@example.com"))

    assert world.stored("account-1").email == "Ada@Example.com"


def test_refused_email_change_leaves_every_field_unchanged(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com", name="Ada"))
    world.add(make_account(account_id="account-2", email="grace@example.com"))

    with pytest.raises(AccountEmailAlreadyInUseError):
        world.service.apply_changes("account-1", ManagedAccountChanges(name="Renamed", email="GRACE@example.com"))

    stored = world.stored("account-1")
    assert (stored.name, stored.email) == ("Ada", "ada@example.com")


# spec: account-email-identity/ee-administrators-ban-and-restore-accounts
def test_ban_and_restore(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com"))

    banned = world.service.apply_changes("account-1", ManagedAccountChanges(status=ManagedStatusTarget.BANNED))
    restored = world.service.apply_changes("account-1", ManagedAccountChanges(status=ManagedStatusTarget.ACTIVE))

    assert (banned.account.status, restored.account.status) == ("banned", "active")


def test_activating_a_pending_account_initializes_it(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com", status=AccountStatus.PENDING))

    world.service.apply_changes("account-1", ManagedAccountChanges(status=ManagedStatusTarget.ACTIVE))

    stored = world.stored("account-1")
    assert stored.status == AccountStatus.ACTIVE
    assert stored.initialized_at is not None


# spec: account-email-identity/ee-administrators-ban-and-restore-accounts
def test_closed_account_cannot_be_reactivated(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com", status=AccountStatus.CLOSED))

    with pytest.raises(AccountStatusTransitionError):
        world.service.apply_changes(
            "account-1", ManagedAccountChanges(name="Renamed", status=ManagedStatusTarget.ACTIVE)
        )

    stored = world.stored("account-1")
    assert (stored.status, stored.name) == (AccountStatus.CLOSED, "Test User")


# spec: account-email-identity/ee-a-replaced-password-clears-the-sign-in-lockout
def test_replaced_password_clears_the_lockout_for_both_addresses(world: ManagedWorld) -> None:
    world.add(make_account(email="Ada@Example.com"))

    result = world.service.apply_changes(
        "account-1",
        ManagedAccountChanges(email="ada.lovelace@example.com", password=GeneratedPassword(reveal=True)),
    )

    stored = world.stored("account-1")
    assert result.generated_password is not None
    assert stored.password is not None
    assert stored.password_salt is not None
    assert compare_password(result.generated_password, stored.password, stored.password_salt)
    assert world.login_failures.cleared == ["ada@example.com", "ada.lovelace@example.com"]


def test_changes_without_a_password_keep_the_lockout(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com"))

    world.service.apply_changes("account-1", ManagedAccountChanges(name="Renamed"))

    assert world.login_failures.cleared == []


def test_changes_to_a_missing_account_are_refused(world: ManagedWorld) -> None:
    with pytest.raises(AccountNotFoundError):
        world.service.apply_changes("missing", ManagedAccountChanges(name="Renamed"))


@pytest.mark.parametrize(
    ("status", "error"),
    [(AccountStatus.BANNED, AccountBannedError), (AccountStatus.CLOSED, AccountClosedError)],
)
# spec: account-email-identity/ee-single-sign-on-refuses-banned-and-closed-accounts
def test_single_sign_on_refuses_disabled_accounts_without_writing(
    world: ManagedWorld, status: AccountStatus, error: type[Exception]
) -> None:
    world.add(make_account(email="ada@example.com", status=status))

    with pytest.raises(error):
        world.service.complete_sso_login("account-1", ip_address="2001:db8::1")

    assert world.stored("account-1").last_login_ip is None


def test_single_sign_on_records_the_login_and_activates_a_pending_account(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com", status=AccountStatus.PENDING))

    account = world.service.complete_sso_login("account-1", ip_address="2001:db8::1")

    assert (account.status, account.last_login_ip, account.last_login_at) == ("active", "2001:db8::1", NOW)
    assert account.initialized_at == NOW


def test_single_sign_on_keeps_an_existing_initialization_time(world: ManagedWorld) -> None:
    account = make_account(email="ada@example.com", status=AccountStatus.PENDING)
    account.initialized_at = _days_ago(3)
    world.add(account)

    recorded = world.service.complete_sso_login("account-1", ip_address="192.0.2.1")

    assert recorded.initialized_at == _days_ago(3)


# spec: account-email-identity/ee-workspace-owners-cannot-be-deleted
def test_workspace_owner_cannot_be_deleted(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com"))
    with world.sessions.begin() as session:
        session.add(make_tenant())
        session.add(TenantAccountJoin(tenant_id="tenant-1", account_id="account-1", role=TenantAccountRole.OWNER))

    with pytest.raises(AccountIsWorkspaceOwnerError):
        world.service.delete("account-1")

    assert world.stored("account-1").email == "ada@example.com"


def test_deleting_a_member_hands_resources_to_the_owner(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com"))
    world.add(make_account(account_id="owner", email="owner@example.com"))
    with world.sessions.begin() as session:
        session.add(make_tenant())
        session.add(TenantAccountJoin(tenant_id="tenant-1", account_id="owner", role=TenantAccountRole.OWNER))
        session.add(TenantAccountJoin(tenant_id="tenant-1", account_id="account-1", role=TenantAccountRole.EDITOR))
        session.add(AccountIntegrate(account_id="account-1", provider="github", open_id="1", encrypted_token=""))
        app = make_app()
        app.maintainer = "account-1"
        session.add(app)

    deletion = world.service.delete("account-1")

    assert (deletion.account.id, deletion.workspace_ids) == ("account-1", ("tenant-1",))
    with world.sessions() as session:
        assert session.get(Account, "account-1") is None
        assert session.scalars(select(TenantAccountJoin.account_id)).all() == ["owner"]
        assert session.scalar(select(AccountIntegrate.id)) is None
        assert session.scalar(select(App.maintainer)) == "owner"


def test_deleting_a_member_of_an_ownerless_workspace_leaves_its_resources(world: ManagedWorld) -> None:
    world.add(make_account(email="ada@example.com"))
    with world.sessions.begin() as session:
        session.add(make_tenant())
        session.add(TenantAccountJoin(tenant_id="tenant-1", account_id="account-1", role=TenantAccountRole.NORMAL))
        app = make_app()
        app.maintainer = "account-1"
        session.add(app)

    deletion = world.service.delete("account-1")

    assert deletion.workspace_ids == ("tenant-1",)
    with world.sessions() as session:
        assert session.get(Account, "account-1") is None
        assert session.scalar(select(TenantAccountJoin.id)) is None
        assert session.scalar(select(App.maintainer)) == "account-1"


# spec: account-email-identity/ee-single-sign-on-resolves-an-address-to-one-account
def test_resolution_prefers_exact_then_oldest_equivalent_then_oldest_letter_case(world: ManagedWorld) -> None:
    world.add(make_account(account_id="case-old", email="Grace@Example.com"), created_at=_days_ago(9), normalized=False)
    world.add(make_account(account_id="alias-old", email="john.doe@gmail.com"), created_at=_days_ago(5))
    world.add(make_account(account_id="alias-new", email="johndoe@gmail.com"), created_at=_days_ago(1))

    assert world.service.resolve("johndoe@gmail.com").id == "alias-new"
    assert world.service.resolve("JohnDoe+sso@gmail.com").id == "alias-old"
    assert world.service.resolve("grace@example.com").id == "case-old"
    with pytest.raises(AccountNotFoundError):
        world.service.resolve("nobody@example.com")


def test_matching_lists_every_holder_of_the_identity_oldest_first(world: ManagedWorld) -> None:
    world.add(make_account(account_id="legacy", email="JohnDoe@Gmail.com"), created_at=_days_ago(3), normalized=False)
    world.add(make_account(account_id="alias", email="john.doe@gmail.com"), created_at=_days_ago(2))
    world.add(make_account(account_id="other", email="jane@gmail.com"), created_at=_days_ago(1))

    assert world.service.find_matching_ids("johndoe@gmail.com") == ("legacy", "alias")
    assert world.service.find_matching_ids("nobody@example.com") == ()
