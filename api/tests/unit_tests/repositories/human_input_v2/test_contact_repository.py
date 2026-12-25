"""SQLite contracts for the current Contact repository."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from sqlite3 import Connection

import pytest
from sqlalchemy import Engine, event, func
from sqlalchemy.orm import Session, sessionmaker

from core.human_input_v2.shared import AccountId, ContactId, DeploymentScope, TenantId, WorkspaceScope
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.human_input_v2 import (
    ContactSubjectType,
    HumanInputContactIdentity,
    HumanInputExternalContactProfile,
    HumanInputPlatformContactWorkspaceEntry,
)
from repositories.account.avatar import validated_account_avatar
from repositories.human_input_v2 import sqlalchemy_contact_repository
from repositories.human_input_v2.contact import (
    ContactError,
    ContactErrorCode,
    ContactQuery,
    ContactType,
    ExternalContact,
)
from repositories.human_input_v2.sqlalchemy_contact_repository import (
    SQLAlchemyContactIMBindingRepository,
    SQLAlchemyContactRepository,
)
from tests.helpers.unit.model_factories import make_upload_file

_NOW = datetime(2026, 8, 30, 8)
_TENANT_A = TenantId("00000000-0000-0000-0000-000000000101")
_TENANT_B = TenantId("00000000-0000-0000-0000-000000000102")
_EMPTY_TENANT = TenantId("00000000-0000-0000-0000-000000000103")
_ADMIN_ACCOUNT = AccountId("00000000-0000-0000-0000-000000000199")
_MISSING_CONTACT = ContactId("00000000-0000-0000-0000-000000000999")


@dataclass(frozen=True, slots=True)
class _ContactIds:
    workspace_shared: ContactId
    platform_beta: ContactId
    external_shared: ContactId
    workspace_delta: ContactId
    platform_echo: ContactId
    external_foxtrot: ContactId
    inactive: ContactId
    unavailable: ContactId
    foreign_platform: ContactId
    foreign_external: ContactId

    @property
    def visible(self) -> tuple[ContactId, ...]:
        return (
            self.workspace_shared,
            self.platform_beta,
            self.external_shared,
            self.workspace_delta,
            self.platform_echo,
            self.external_foxtrot,
        )


@dataclass(frozen=True, slots=True)
class _RepositoryContext:
    engine: Engine
    sessions: sessionmaker[Session]
    contact_ids: _ContactIds
    candidate_ids: tuple[ContactId, ...]


def _tenant(tenant_id: TenantId, name: str) -> Tenant:
    tenant = Tenant(name=name)
    tenant.id = str(tenant_id)
    return tenant


def _account(
    account_id: AccountId,
    *,
    name: str,
    email: str,
    created_at: datetime,
    status: AccountStatus = AccountStatus.ACTIVE,
) -> Account:
    account = Account(name=name, email=email, status=status)
    account.id = str(account_id)
    account.created_at = created_at
    account.updated_at = created_at
    return account


def _account_identity(account_id: AccountId, contact_id: ContactId, created_at: datetime) -> HumanInputContactIdentity:
    identity = HumanInputContactIdentity(
        subject_type=ContactSubjectType.ACCOUNT,
        account_id=str(account_id),
    )
    identity.id = str(contact_id)
    identity.created_at = created_at
    identity.updated_at = created_at
    return identity


def _membership(tenant_id: TenantId, account_id: AccountId) -> TenantAccountJoin:
    return TenantAccountJoin(
        tenant_id=str(tenant_id),
        account_id=str(account_id),
        role=TenantAccountRole.NORMAL,
    )


def _platform_entry(
    tenant_id: TenantId,
    contact_id: ContactId,
    *,
    created_at: datetime,
) -> HumanInputPlatformContactWorkspaceEntry:
    entry = HumanInputPlatformContactWorkspaceEntry(
        tenant_id=str(tenant_id),
        contact_id=str(contact_id),
        added_by_account_id=str(_ADMIN_ACCOUNT),
    )
    entry.created_at = created_at
    entry.updated_at = created_at
    return entry


def _external_records(
    tenant_id: TenantId,
    contact_id: ContactId,
    *,
    name: str,
    email: str,
    created_at: datetime,
) -> tuple[HumanInputContactIdentity, HumanInputExternalContactProfile]:
    identity = HumanInputContactIdentity(subject_type=ContactSubjectType.EXTERNAL)
    identity.id = str(contact_id)
    identity.created_at = created_at
    identity.updated_at = created_at
    profile = HumanInputExternalContactProfile(
        contact_id=str(contact_id),
        tenant_id=str(tenant_id),
        name=name,
        normalized_name=name.casefold(),
        email=email,
        normalized_email=email.strip().casefold(),
        avatar_file_id=None,
    )
    profile.created_at = created_at
    profile.updated_at = created_at
    return identity, profile


@pytest.fixture
def contact_repository_context(sqlite_engine: Engine) -> _RepositoryContext:
    ids = _ContactIds(
        workspace_shared=ContactId("00000000-0000-0000-0000-000000000301"),
        platform_beta=ContactId("00000000-0000-0000-0000-000000000302"),
        external_shared=ContactId("00000000-0000-0000-0000-000000000303"),
        workspace_delta=ContactId("00000000-0000-0000-0000-000000000304"),
        platform_echo=ContactId("00000000-0000-0000-0000-000000000305"),
        external_foxtrot=ContactId("00000000-0000-0000-0000-000000000306"),
        inactive=ContactId("00000000-0000-0000-0000-000000000307"),
        unavailable=ContactId("00000000-0000-0000-0000-000000000308"),
        foreign_platform=ContactId("00000000-0000-0000-0000-000000000309"),
        foreign_external=ContactId("00000000-0000-0000-0000-000000000310"),
    )
    account_specs = (
        (
            AccountId("00000000-0000-0000-0000-000000000201"),
            ids.workspace_shared,
            "Alpha Shared",
            "Shared@Example.com",
            AccountStatus.ACTIVE,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000202"),
            ids.platform_beta,
            "Beta Platform",
            "beta@example.com",
            AccountStatus.ACTIVE,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000204"),
            ids.workspace_delta,
            "Delta Workspace",
            "delta@example.com",
            AccountStatus.ACTIVE,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000205"),
            ids.platform_echo,
            "Echo Shared",
            "echo@example.com",
            AccountStatus.ACTIVE,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000207"),
            ids.inactive,
            "Inactive Account",
            "inactive@example.com",
            AccountStatus.BANNED,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000208"),
            ids.unavailable,
            "Unavailable Candidate",
            "unavailable@example.com",
            AccountStatus.ACTIVE,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000209"),
            ids.foreign_platform,
            "Foreign Platform",
            "foreign-platform@example.com",
            AccountStatus.ACTIVE,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000291"),
            ContactId("00000000-0000-0000-0000-000000000391"),
            "Pending Platform",
            "pending@example.com",
            AccountStatus.PENDING,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000292"),
            ContactId("00000000-0000-0000-0000-000000000392"),
            "Uninitialized Member",
            "uninitialized@example.com",
            AccountStatus.UNINITIALIZED,
        ),
        (
            AccountId("00000000-0000-0000-0000-000000000293"),
            ContactId("00000000-0000-0000-0000-000000000393"),
            "Closed Member",
            "closed@example.com",
            AccountStatus.CLOSED,
        ),
    )
    account_rows: list[object] = [
        _tenant(_TENANT_A, "Tenant A"),
        _tenant(_TENANT_B, "Tenant B"),
        _tenant(_EMPTY_TENANT, "Empty Tenant"),
        _account(
            _ADMIN_ACCOUNT,
            name="Admin",
            email="admin@example.com",
            created_at=_NOW - timedelta(minutes=1),
        ),
    ]
    candidate_ids: list[ContactId] = []
    for position, (account_id, contact_id, name, email, status) in enumerate(account_specs, start=1):
        created_at = _NOW + timedelta(minutes=position)
        account_rows.extend(
            (
                _account(account_id, name=name, email=email, status=status, created_at=created_at),
                _account_identity(account_id, contact_id, created_at),
            )
        )
        if status is AccountStatus.ACTIVE:
            candidate_ids.append(contact_id)

    external_shared = _external_records(
        _TENANT_A,
        ids.external_shared,
        name="Charlie Shared",
        email="shared@example.com",
        created_at=_NOW + timedelta(minutes=3),
    )
    external_foxtrot = _external_records(
        _TENANT_A,
        ids.external_foxtrot,
        name="Foxtrot External",
        email="foxtrot@example.com",
        created_at=_NOW + timedelta(minutes=6),
    )
    foreign_external = _external_records(
        _TENANT_B,
        ids.foreign_external,
        name="Foreign Shared",
        email="shared@example.com",
        created_at=_NOW + timedelta(minutes=10),
    )
    account_rows.extend(
        (
            _membership(_TENANT_A, AccountId("00000000-0000-0000-0000-000000000201")),
            _platform_entry(_TENANT_A, ids.workspace_shared, created_at=_NOW + timedelta(minutes=1)),
            _platform_entry(_TENANT_A, ids.platform_beta, created_at=_NOW + timedelta(minutes=2)),
            _membership(_TENANT_A, AccountId("00000000-0000-0000-0000-000000000204")),
            _platform_entry(_TENANT_A, ids.platform_echo, created_at=_NOW + timedelta(minutes=5)),
            _membership(_TENANT_A, AccountId("00000000-0000-0000-0000-000000000207")),
            _platform_entry(_TENANT_B, ids.foreign_platform, created_at=_NOW + timedelta(minutes=9)),
            _membership(_TENANT_B, AccountId("00000000-0000-0000-0000-000000000202")),
            _platform_entry(_TENANT_B, ids.workspace_shared, created_at=_NOW),
            _platform_entry(_TENANT_A, ContactId("00000000-0000-0000-0000-000000000391"), created_at=_NOW),
            _membership(_TENANT_A, AccountId("00000000-0000-0000-0000-000000000292")),
            _platform_entry(_TENANT_A, ContactId("00000000-0000-0000-0000-000000000392"), created_at=_NOW),
            _membership(_TENANT_A, AccountId("00000000-0000-0000-0000-000000000293")),
            _membership(_TENANT_A, _ADMIN_ACCOUNT),
            _platform_entry(_TENANT_A, _MISSING_CONTACT, created_at=_NOW),
            _account_identity(
                AccountId("00000000-0000-0000-0000-000000000294"),
                ContactId("00000000-0000-0000-0000-000000000394"),
                _NOW,
            ),
            _platform_entry(_TENANT_A, ContactId("00000000-0000-0000-0000-000000000394"), created_at=_NOW),
            *external_shared,
            *external_foxtrot,
            *foreign_external,
        )
    )
    sessions = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
    with sessions.begin() as session:
        session.add_all(account_rows)

    return _RepositoryContext(sqlite_engine, sessions, ids, tuple(candidate_ids))


@pytest.mark.parametrize(
    ("tenant_id", "query", "expected_attribute"),
    [
        (_TENANT_A, ContactQuery(), "visible"),
        (_TENANT_A, ContactQuery(keyword="  SHARED  "), "shared"),
        (_TENANT_A, ContactQuery(contact_type=ContactType.WORKSPACE), "workspace"),
        (_TENANT_A, ContactQuery(contact_type=ContactType.PLATFORM), "platform"),
        (_TENANT_A, ContactQuery(contact_type=ContactType.EXTERNAL), "external"),
        (_TENANT_A, ContactQuery(keyword="  "), "visible"),
        (_TENANT_A, ContactQuery(keyword="  SHARED  ", contact_type=ContactType.WORKSPACE), "shared_workspace"),
        (_TENANT_A, ContactQuery(keyword="shared", contact_type=ContactType.PLATFORM), "shared_platform"),
        (_TENANT_A, ContactQuery(keyword="shared", contact_type=ContactType.EXTERNAL), "shared_external"),
        (_TENANT_A, ContactQuery(keyword="BETA@EXAMPLE.COM"), "email"),
        (_TENANT_A, ContactQuery(keyword="no-such-contact"), "empty"),
        (_TENANT_B, ContactQuery(), "foreign_tenant"),
        (_EMPTY_TENANT, ContactQuery(), "empty"),
    ],
)
def test_count_and_list_apply_identical_filters(
    contact_repository_context: _RepositoryContext,
    tenant_id: TenantId,
    query: ContactQuery,
    expected_attribute: str,
) -> None:
    ids = contact_repository_context.contact_ids
    expected_by_attribute = {
        "visible": set(ids.visible),
        "shared": {ids.workspace_shared, ids.external_shared, ids.platform_echo},
        "workspace": {ids.workspace_shared, ids.workspace_delta},
        "platform": {ids.platform_beta, ids.platform_echo},
        "external": {ids.external_shared, ids.external_foxtrot},
        "shared_workspace": {ids.workspace_shared},
        "shared_platform": {ids.platform_echo},
        "shared_external": {ids.external_shared},
        "email": {ids.platform_beta},
        "empty": set(),
        "foreign_tenant": {ids.workspace_shared, ids.platform_beta, ids.foreign_platform, ids.foreign_external},
    }
    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        contact_page = repository.list_contact(tenant_id, page=1, limit=100, query=query)
        count = repository.count_contact(tenant_id, query)

    expected_ids = expected_by_attribute[expected_attribute]
    assert count == len(expected_ids)
    assert len(contact_page.items) == len(expected_ids)
    assert {contact.id for contact in contact_page.items} == expected_ids


def test_filtering_precedes_pagination(contact_repository_context: _RepositoryContext) -> None:
    ids = contact_repository_context.contact_ids
    query = ContactQuery(keyword="shared")

    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        second_match = repository.list_contact(_TENANT_A, page=2, limit=1, query=query)

    assert tuple(contact.id for contact in second_match.items) == (ids.external_shared,)


def test_ee_organization_directory_does_not_require_workspace_visibility(
    contact_repository_context: _RepositoryContext,
) -> None:
    """EE Organization admission is Account availability, independently of any workspace projection."""
    ids = contact_repository_context.contact_ids
    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        organization = repository.list_organization_contacts(DeploymentScope(), 1, 100)
        assert {contact.id for contact in organization} == {
            ids.workspace_shared,
            ids.platform_beta,
            ids.workspace_delta,
            ids.platform_echo,
            ids.unavailable,
            ids.foreign_platform,
        }
        assert repository.count_organization_contacts(DeploymentScope(), "") == 6
        for contact in organization:
            assert repository.get_organization_contact(DeploymentScope(), contact.id) == contact
        assert repository.get_organization_contact(DeploymentScope(), ids.inactive) is None
        assert repository.get_organization_contact(DeploymentScope(), ids.external_shared) is None
        assert repository.get_organization_contact(DeploymentScope(), ids.foreign_external) is None
        assert repository.get_contacts_by_id(_TENANT_A, ids.unavailable) is None
        assert repository.get_contacts_by_id(_TENANT_A, ids.foreign_platform) is None


def test_ce_saas_organization_directory_is_limited_to_current_tenant_members(
    contact_repository_context: _RepositoryContext,
) -> None:
    """CE/SaaS Organization Directory excludes External Contacts and foreign Account projections."""
    ids = contact_repository_context.contact_ids
    scope = WorkspaceScope(_TENANT_A)
    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        organization = repository.list_organization_contacts(scope, 1, 100)
        assert {contact.id for contact in organization} == {ids.workspace_shared, ids.workspace_delta}
        assert repository.count_organization_contacts(scope, "") == 2
        for contact in organization:
            assert repository.get_organization_contact(scope, contact.id) == contact
        for excluded in (
            ids.platform_beta,
            ids.platform_echo,
            ids.external_shared,
            ids.inactive,
            ids.unavailable,
            ids.foreign_platform,
            ids.foreign_external,
        ):
            assert repository.get_organization_contact(scope, excluded) is None
        matching = repository.list_organization_contacts(scope, 1, 1, "SHARED")
        assert tuple(contact.id for contact in matching) == (ids.workspace_shared,)
        assert repository.count_organization_contacts(scope, "SHARED") == 1
        assert repository.list_organization_contacts(scope, 2, 1, "SHARED") == ()


@pytest.mark.parametrize(
    ("page", "expected_slice"),
    [
        (1, slice(0, 2)),
        (2, slice(2, 4)),
        (3, slice(4, 6)),
        (4, slice(6, 8)),
    ],
    ids=("first", "middle", "final", "out-of-range"),
)
def test_list_contact_page_boundaries(
    contact_repository_context: _RepositoryContext,
    page: int,
    expected_slice: slice,
) -> None:
    expected_ids = contact_repository_context.contact_ids.visible[expected_slice]

    with contact_repository_context.sessions() as session:
        contact_page = SQLAlchemyContactRepository(session).list_contact(_TENANT_A, page=page, limit=2)

    assert tuple(contact.id for contact in contact_page.items) == expected_ids
    assert contact_page.page == page
    assert contact_page.limit == 2


@pytest.mark.parametrize(("page", "limit"), [(0, 1), (-1, 1), (1, 0), (1, -1)])
def test_list_contact_rejects_non_positive_page_boundaries(
    contact_repository_context: _RepositoryContext,
    page: int,
    limit: int,
) -> None:
    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        with pytest.raises(ValueError, match="must be positive"):
            repository.list_contact(_TENANT_A, page=page, limit=limit)


def test_public_count_and_list_calls_use_bounded_database_queries_and_indexed_owner_lookups(
    contact_repository_context: _RepositoryContext,
) -> None:
    captured: list[tuple[str, tuple[object, ...]]] = []

    def capture_statement(
        _connection: object,
        _cursor: object,
        statement: str,
        parameters: tuple[object, ...],
        _context: object,
        _executemany: bool,
    ) -> None:
        captured.append((statement, parameters))

    event.listen(contact_repository_context.engine, "before_cursor_execute", capture_statement)
    try:
        with contact_repository_context.sessions() as session:
            repository = SQLAlchemyContactRepository(session)
            repository.count_contact(_TENANT_A, ContactQuery(keyword="shared"))
            repository.list_contact(_TENANT_A, page=2, limit=1, query=ContactQuery(keyword="shared"))
    finally:
        event.remove(contact_repository_context.engine, "before_cursor_execute", capture_statement)

    assert len(captured) == 2
    list_statement, list_parameters = captured[1]
    assert "LIMIT" in list_statement.upper()
    assert "OFFSET" in list_statement.upper()
    with contact_repository_context.engine.connect() as connection:
        plan_rows = connection.exec_driver_sql(
            f"EXPLAIN QUERY PLAN {list_statement}",
            list_parameters,
        ).all()

    plan = "\n".join(str(row[-1]) for row in plan_rows)
    assert "tenant_account_joins" in plan
    assert "human_input_platform_contact_workspace_entries" in plan
    assert "human_input_external_contact_profiles" in plan
    assert "USING" in plan


def test_detail_batch_and_availability_are_tenant_scoped_and_order_agnostic(
    contact_repository_context: _RepositoryContext,
) -> None:
    ids = contact_repository_context.contact_ids
    account_ids = (
        AccountId("00000000-0000-0000-0000-000000000201"),
        AccountId("00000000-0000-0000-0000-000000000202"),
        AccountId("00000000-0000-0000-0000-000000000207"),
        AccountId("00000000-0000-0000-0000-000000000208"),
        AccountId("00000000-0000-0000-0000-000000000209"),
        _ADMIN_ACCOUNT,
        AccountId("00000000-0000-0000-0000-000000000299"),
    )
    requested_ids = (
        ids.workspace_shared,
        ids.platform_beta,
        ids.workspace_shared,
        ids.inactive,
        ids.unavailable,
        ids.foreign_platform,
        ids.foreign_external,
        _MISSING_CONTACT,
    )

    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        assert repository.get_contacts_by_id(_TENANT_A, ids.workspace_shared) is not None
        for unavailable_id in (
            ids.inactive,
            ids.unavailable,
            ids.foreign_platform,
            ids.foreign_external,
            _MISSING_CONTACT,
        ):
            assert repository.get_contacts_by_id(_TENANT_A, unavailable_id) is None
        contacts = repository.get_contacts_by_ids(_TENANT_A, requested_ids)
        availability = repository.available(_TENANT_A, requested_ids)
        foreign_contacts = repository.get_contacts_by_ids(
            _TENANT_B,
            (ids.foreign_platform, ids.foreign_external),
        )
        foreign_availability = repository.available(
            _TENANT_B,
            (ids.foreign_platform, ids.foreign_external),
        )
        contacts_by_account = repository.get_contacts_by_account_ids(_TENANT_A, (*account_ids, account_ids[0]))
        assert repository.get_contacts_by_account_ids(_TENANT_A, ()) == {}
        for account_id in account_ids:
            assert repository.get_contact_by_account_id(_TENANT_A, account_id) == contacts_by_account.get(account_id)

    returned_ids = {contact.id for contact in contacts}
    assert returned_ids == {ids.workspace_shared, ids.platform_beta}
    assert len(contacts) == len(returned_ids)
    assert availability == {
        ids.workspace_shared: True,
        ids.platform_beta: True,
        ids.inactive: False,
        ids.unavailable: False,
        ids.foreign_platform: False,
        ids.foreign_external: False,
        _MISSING_CONTACT: False,
    }
    assert {contact.id for contact in foreign_contacts} == {ids.foreign_platform, ids.foreign_external}
    assert foreign_availability == {ids.foreign_platform: True, ids.foreign_external: True}
    assert {account_id: contact.id for account_id, contact in contacts_by_account.items()} == {
        account_ids[0]: ids.workspace_shared,
        account_ids[1]: ids.platform_beta,
    }


def test_account_and_external_contacts_with_one_normalized_email_both_match(
    contact_repository_context: _RepositoryContext,
) -> None:
    ids = contact_repository_context.contact_ids

    with contact_repository_context.sessions() as session:
        contacts = SQLAlchemyContactRepository(session).query_contacts_by_email(
            _TENANT_A,
            ("  SHARED@example.COM  ", "shared@example.com"),
        )

    assert {contact.id for contact in contacts} == {ids.workspace_shared, ids.external_shared}
    assert len(contacts) == 2


@pytest.mark.parametrize(
    ("tenant_id", "shared_type", "beta_type"),
    [
        (_TENANT_A, ContactType.WORKSPACE, ContactType.PLATFORM),
        (_TENANT_B, ContactType.PLATFORM, ContactType.WORKSPACE),
    ],
)
def test_membership_takes_precedence_over_platform_visibility(
    contact_repository_context: _RepositoryContext,
    tenant_id: TenantId,
    shared_type: ContactType,
    beta_type: ContactType,
) -> None:
    contact_id = contact_repository_context.contact_ids.workspace_shared

    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        contact = repository.get_contacts_by_id(tenant_id, contact_id)
        beta = repository.get_contacts_by_id(tenant_id, contact_repository_context.contact_ids.platform_beta)

    assert contact is not None
    assert contact.id == contact_id
    assert contact.type is shared_type
    assert beta is not None
    assert beta.id == contact_repository_context.contact_ids.platform_beta
    assert beta.type is beta_type


def test_account_contact_avatar_projection_rejects_unowned_or_unsafe_legacy_values(
    contact_repository_context: _RepositoryContext,
) -> None:
    account_ids = {
        "workspace": AccountId("00000000-0000-0000-0000-000000000201"),
        "platform": AccountId("00000000-0000-0000-0000-000000000202"),
        "wrong_owner": AccountId("00000000-0000-0000-0000-000000000204"),
        "unsafe_format": AccountId("00000000-0000-0000-0000-000000000205"),
        "candidate": AccountId("00000000-0000-0000-0000-000000000208"),
        "blank_candidate": AccountId("00000000-0000-0000-0000-000000000209"),
    }
    avatar_ids = {
        "owned": "10000000-0000-0000-0000-000000000001",
        "wrong_owner": "10000000-0000-0000-0000-000000000002",
        "unsafe_format": "10000000-0000-0000-0000-000000000003",
        "candidate": "10000000-0000-0000-0000-000000000004",
        "external": "10000000-0000-0000-0000-000000000005",
    }
    external_url = "https://avatars.example.com/platform.png"

    with contact_repository_context.sessions.begin() as session:
        workspace = session.get(Account, str(account_ids["workspace"]))
        platform = session.get(Account, str(account_ids["platform"]))
        wrong_owner = session.get(Account, str(account_ids["wrong_owner"]))
        unsafe_format = session.get(Account, str(account_ids["unsafe_format"]))
        candidate = session.get(Account, str(account_ids["candidate"]))
        blank_candidate = session.get(Account, str(account_ids["blank_candidate"]))
        assert workspace is not None
        assert platform is not None
        assert wrong_owner is not None
        assert unsafe_format is not None
        assert candidate is not None
        assert blank_candidate is not None
        workspace.avatar = avatar_ids["owned"]
        platform.avatar = external_url
        wrong_owner.avatar = avatar_ids["wrong_owner"]
        unsafe_format.avatar = avatar_ids["unsafe_format"]
        candidate.avatar = avatar_ids["candidate"]
        blank_candidate.avatar = ""
        session.add_all(
            [
                make_upload_file(
                    file_id=avatar_ids["owned"],
                    tenant_id=str(_TENANT_A),
                    created_by=str(account_ids["workspace"]),
                    extension="png",
                    mime_type="image/png",
                    created_at=_NOW,
                ),
                make_upload_file(
                    file_id=avatar_ids["wrong_owner"],
                    tenant_id=str(_TENANT_A),
                    created_by=str(account_ids["workspace"]),
                    extension="jpg",
                    mime_type="image/jpeg",
                    created_at=_NOW,
                ),
                make_upload_file(
                    file_id=avatar_ids["unsafe_format"],
                    tenant_id=str(_TENANT_A),
                    created_by=str(account_ids["unsafe_format"]),
                    extension="svg",
                    mime_type="image/svg+xml",
                    created_at=_NOW,
                ),
                make_upload_file(
                    file_id=avatar_ids["candidate"],
                    tenant_id=str(_TENANT_A),
                    created_by=str(account_ids["candidate"]),
                    name="avatar.webp",
                    extension="webp",
                    mime_type="image/png",
                    created_at=_NOW,
                ),
                make_upload_file(
                    file_id=avatar_ids["external"],
                    tenant_id=str(_TENANT_A),
                    created_by=str(_ADMIN_ACCOUNT),
                    extension="gif",
                    mime_type="image/gif",
                    created_at=_NOW,
                ),
            ]
        )
        session.flush()
        repository = SQLAlchemyContactRepository(session)
        current_external = repository.get_contacts_by_id(
            _TENANT_A,
            contact_repository_context.contact_ids.external_shared,
        )
        assert current_external is not None
        assert current_external.email is not None
        repository.save_external_contact(
            _TENANT_A,
            ExternalContact(
                current_external.id,
                current_external.name,
                current_external.email,
                avatar_ids["external"],
                current_external.created_at,
            ),
        )

    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        contacts = {contact.id: contact for contact in repository.list_contact(_TENANT_A, page=1, limit=100).items}
        candidates = {
            candidate.id: candidate
            for candidate in repository.list_organization_contacts(DeploymentScope(), page=1, limit=100)
        }

    ids = contact_repository_context.contact_ids
    assert contacts[ids.workspace_shared].avatar_file_id == avatar_ids["owned"]
    assert contacts[ids.platform_beta].avatar_file_id == external_url
    assert contacts[ids.workspace_delta].avatar_file_id is None
    assert contacts[ids.platform_echo].avatar_file_id is None
    assert contacts[ids.external_shared].avatar_file_id == avatar_ids["external"]
    assert candidates[ids.unavailable].avatar_file_id == avatar_ids["candidate"]
    assert candidates[ids.foreign_platform].avatar_file_id is None


def test_organization_count_list_keyword_and_pagination_share_one_contact_set(
    contact_repository_context: _RepositoryContext,
) -> None:
    expected_ids = set(contact_repository_context.candidate_ids)

    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactRepository(session)
        first_page = repository.list_organization_contacts(DeploymentScope(), page=1, limit=2)
        middle_page = repository.list_organization_contacts(DeploymentScope(), page=2, limit=2)
        final_page = repository.list_organization_contacts(DeploymentScope(), page=3, limit=2)
        out_of_range = repository.list_organization_contacts(DeploymentScope(), page=4, limit=2)
        count = repository.count_organization_contacts(DeploymentScope(), "")
        keyword_page = repository.list_organization_contacts(DeploymentScope(), page=1, limit=10, keyword="UNAVAILABLE")
        keyword_count = repository.count_organization_contacts(DeploymentScope(), keyword="  unavailable  ")

    paged_ids = {candidate.id for candidate in (*first_page, *middle_page, *final_page)}
    assert count == len(expected_ids)
    assert paged_ids == expected_ids
    assert out_of_range == ()
    assert keyword_count == len(keyword_page) == 1
    assert {candidate.id for candidate in keyword_page} == {contact_repository_context.contact_ids.unavailable}


def test_organization_candidate_pagination_validates_only_returned_avatars(
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    evaluated_avatars: list[str | None] = []

    def record_avatar_validation(avatar: str | None) -> str | None:
        evaluated_avatars.append(avatar)
        return avatar

    monkeypatch.setattr(
        sqlalchemy_contact_repository,
        "validated_account_avatar",
        lambda: func.record_avatar_validation(validated_account_avatar()),
    )
    with Session(sqlite_engine) as session:
        # Reverse the creation order so the sort replaces candidates while scanning the records.
        for position in range(10):
            account_id = AccountId(f"00000000-0000-0000-1000-{position:012d}")
            contact_id = ContactId(f"00000000-0000-0000-2000-{position:012d}")
            created_at = _NOW - timedelta(seconds=position)
            account = _account(
                account_id,
                name=f"Candidate {position}",
                email=f"{position}@example.com",
                created_at=created_at,
            )
            account.avatar = f"https://example.com/{position}.png"
            session.add_all([account, _account_identity(account_id, contact_id, created_at)])
        session.flush()
        connection = session.connection().connection.driver_connection
        assert isinstance(connection, Connection)
        connection.create_function("record_avatar_validation", 1, record_avatar_validation)

        candidates = SQLAlchemyContactRepository(session).list_organization_contacts(DeploymentScope(), page=2, limit=2)

    expected_avatars = ["https://example.com/7.png", "https://example.com/6.png"]
    assert [candidate.avatar_file_id for candidate in candidates] == expected_avatars
    assert len(evaluated_avatars) == len(expected_avatars)
    assert set(evaluated_avatars) == set(expected_avatars)


def test_candidate_contact_id_round_trips_through_platform_entry_creation(
    contact_repository_context: _RepositoryContext,
) -> None:
    expected_id = contact_repository_context.contact_ids.unavailable

    with contact_repository_context.sessions.begin() as session:
        repository = SQLAlchemyContactRepository(session)
        candidates = repository.list_organization_contacts(DeploymentScope(), page=1, limit=10, keyword="unavailable")
        assert len(candidates) == 1
        candidate = candidates[0]
        repository.create_platform_entry(_TENANT_A, candidate.id, _ADMIN_ACCOUNT)
        created_contact = repository.get_contacts_by_id(_TENANT_A, candidate.id)

    assert candidate.id == expected_id
    assert created_contact is not None
    assert created_contact.id == candidate.id
    assert created_contact.type is ContactType.PLATFORM


def test_account_contact_provisioning_is_idempotent_and_compensatable(
    contact_repository_context: _RepositoryContext,
) -> None:
    missing_account_id = AccountId("00000000-0000-0000-0000-000000000998")
    with contact_repository_context.sessions.begin() as session:
        repository = SQLAlchemyContactRepository(session)
        with pytest.raises(ContactError) as missing:
            repository.provision_account_backed_contact(missing_account_id)
        assert missing.value.code is ContactErrorCode.ACCOUNT_NOT_FOUND

        contact_id = repository.provision_account_backed_contact(_ADMIN_ACCOUNT)
        assert repository.provision_account_backed_contact(_ADMIN_ACCOUNT) == contact_id
        repository.delete_account_identity_after_failed_creation(_ADMIN_ACCOUNT)
        assert repository.get_contacts_by_id(_TENANT_A, contact_id) is None


def test_external_contact_lifecycle_is_tenant_owned_and_conflict_safe(
    contact_repository_context: _RepositoryContext,
) -> None:
    contact_id = ContactId("00000000-0000-0000-0000-000000000399")
    original = ExternalContact(contact_id, "New External", "new@example.com", None, _NOW)
    updated = ExternalContact(contact_id, "Updated External", "updated@example.com", None, _NOW)

    with contact_repository_context.sessions.begin() as session:
        repository = SQLAlchemyContactRepository(session)
        assert repository.query_contacts_by_email(_TENANT_A, ()) == ()
        assert repository.get_contacts_by_ids(_TENANT_A, ()) == ()
        created = repository.save_external_contact(_TENANT_A, original)
        assert (created.id, created.name, created.email) == (contact_id, "New External", "new@example.com")
        stored = repository.save_external_contact(_TENANT_A, updated)
        assert (stored.id, stored.name, stored.email) == (contact_id, "Updated External", "updated@example.com")
        repository.delete_external_contact(_TENANT_A, updated)
        with pytest.raises(ContactError) as missing:
            repository.delete_external_contact(_TENANT_A, updated)
        assert missing.value.code is ContactErrorCode.NOT_FOUND

        invalid_owner = ExternalContact(
            contact_repository_context.contact_ids.workspace_shared,
            "Invalid",
            "invalid@example.com",
            None,
            _NOW,
        )
        with pytest.raises(ContactError) as invalid:
            repository.save_external_contact(_TENANT_A, invalid_owner)
        assert invalid.value.code is ContactErrorCode.INVALID_OWNER

    duplicate_id = ContactId("00000000-0000-0000-0000-000000000398")
    duplicate = ExternalContact(duplicate_id, "Duplicate", "foxtrot@example.com", None, _NOW)
    with contact_repository_context.sessions() as session:
        with pytest.raises(ContactError) as conflict:
            SQLAlchemyContactRepository(session).save_external_contact(_TENANT_A, duplicate)
        assert conflict.value.code is ContactErrorCode.CONFLICT


def test_platform_entry_deletion_and_missing_candidate_are_explicit(
    contact_repository_context: _RepositoryContext,
) -> None:
    contact_id = contact_repository_context.contact_ids.platform_beta
    with contact_repository_context.sessions.begin() as session:
        repository = SQLAlchemyContactRepository(session)
        repository.delete_platform_entry(_TENANT_A, contact_id)
        assert repository.get_contacts_by_id(_TENANT_A, contact_id) is None
        with pytest.raises(ContactError) as missing:
            repository.create_platform_entry(_TENANT_A, _MISSING_CONTACT, _ADMIN_ACCOUNT)
        assert missing.value.code is ContactErrorCode.NOT_FOUND


def test_contact_binding_projection_short_circuits_without_a_channel_or_contacts(
    contact_repository_context: _RepositoryContext,
) -> None:
    with contact_repository_context.sessions() as session:
        repository = SQLAlchemyContactIMBindingRepository(session, None)
        assert repository.get_im_bindings(_TENANT_A, ()) == ()
        assert repository.get_im_bindings(_TENANT_A, (contact_repository_context.contact_ids.workspace_shared,)) == ()
