"""Verify shared log identity search against committed SQLite rows."""

from collections.abc import Sequence
from uuid import uuid4

import pytest
from sqlalchemy import literal, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from models.account import Account
from models.enums import EndUserType
from models.model import EndUser
from repositories.log_identity_queries import _account_search_statement, search_log_identities
from services.entities.log_identity import ConsoleLogIdentity, ConsoleLogIdentitySource


def test_account_search_materializes_scoped_account_ids_on_postgresql() -> None:
    """Materialize app-scoped account IDs first so PostgreSQL probes accounts by PK."""
    visible_account_ids = select(literal("account-1").label("account_id")).distinct()
    statement = _account_search_statement(
        visible_account_ids=visible_account_ids,
        account_match=Account.name.ilike("%alice%", escape="\\"),
    )

    compiled = str(statement.compile(dialect=postgresql.dialect()))

    assert "WITH visible_log_accounts AS MATERIALIZED" in compiled
    assert "JOIN visible_log_accounts ON accounts.id = visible_log_accounts." in compiled
    assert "EXISTS" not in compiled


_TENANT_ID = "11111111-1111-4111-8111-111111111111"
_OTHER_TENANT_ID = "22222222-2222-4222-8222-222222222222"


def _end_user(session_id: str, *, tenant_id: str = _TENANT_ID, end_user_id: str | None = None) -> EndUser:
    end_user = EndUser(tenant_id=tenant_id, type=EndUserType.SERVICE_API, session_id=session_id, app_id=str(uuid4()))
    if end_user_id is not None:
        end_user.id = end_user_id
    return end_user


def _search(
    session: Session,
    keyword: str,
    *,
    visible_end_users: Sequence[EndUser] = (),
    visible_accounts: Sequence[Account] = (),
    fallback_to_end_user_id: bool = False,
) -> tuple[ConsoleLogIdentity, ...]:
    """Search with caller predicates that admit exactly the given rows and nothing about tenants."""
    return search_log_identities(
        session,
        tenant_id=_TENANT_ID,
        keyword=keyword,
        end_user_visible=EndUser.id.in_([end_user.id for end_user in visible_end_users]),
        visible_account_ids=select(Account.id).where(Account.id.in_([account.id for account in visible_accounts])),
        fallback_to_end_user_id=fallback_to_end_user_id,
    )


def _end_user_ids(identities: Sequence[ConsoleLogIdentity]) -> list[str]:
    return [identity.id for identity in identities if identity.source == ConsoleLogIdentitySource.END_USER]


def test_end_user_search_stays_in_the_requested_tenant_even_when_the_caller_admits_another(
    sqlite_session: Session,
) -> None:
    """Tenant isolation is the helper's own contract, not something it borrows from caller predicates."""
    own = _end_user("alice@example.com")
    foreign = _end_user("alice@example.com", tenant_id=_OTHER_TENANT_ID)
    sqlite_session.add_all([own, foreign])
    sqlite_session.commit()

    matches = _search(sqlite_session, "alice", visible_end_users=[own, foreign])

    assert _end_user_ids(matches) == [own.id]


def test_end_user_search_returns_only_rows_the_caller_marks_visible(sqlite_session: Session) -> None:
    visible = _end_user("visible-alice")
    hidden = _end_user("hidden-alice")
    sqlite_session.add_all([visible, hidden])
    sqlite_session.commit()

    assert _end_user_ids(_search(sqlite_session, "alice", visible_end_users=[visible])) == [visible.id]


def test_exact_session_matches_come_before_substring_matches(sqlite_session: Session) -> None:
    # The exact match has the highest ID, so ordering by ID alone would put it last.
    exact = _end_user("bob", end_user_id="ffffffff-ffff-4fff-bfff-ffffffffffff")
    substrings = [
        _end_user(f"{prefix}-bob", end_user_id=f"0000000{index}-0000-4000-8000-000000000000")
        for index, prefix in enumerate(("a", "b", "c"), start=1)
    ]
    sqlite_session.add_all([*substrings, exact])
    sqlite_session.commit()

    matches = _search(sqlite_session, "bob", visible_end_users=[exact, *substrings])

    assert _end_user_ids(matches) == [exact.id, *(user.id for user in substrings)]


def test_like_wildcards_in_the_keyword_match_literally(sqlite_session: Session) -> None:
    literal_percent = _end_user("100%_done")
    lookalike = _end_user("100 and done")
    sqlite_session.add_all([literal_percent, lookalike])
    sqlite_session.commit()

    matches = _search(sqlite_session, "100%_", visible_end_users=[literal_percent, lookalike])

    assert _end_user_ids(matches) == [literal_percent.id]


def test_uuid_keyword_matches_end_user_and_account_ids(sqlite_session: Session) -> None:
    end_user = _end_user("someone")
    account = Account(name="Carol", email=f"{uuid4()}@example.com")
    sqlite_session.add_all([end_user, account])
    sqlite_session.commit()

    by_end_user_id = _search(sqlite_session, end_user.id, visible_end_users=[end_user], visible_accounts=[account])
    by_account_id = _search(sqlite_session, account.id, visible_end_users=[end_user], visible_accounts=[account])

    assert by_end_user_id == (ConsoleLogIdentity(end_user.id, "someone", ConsoleLogIdentitySource.END_USER),)
    assert by_account_id == (ConsoleLogIdentity(account.id, "Carol", ConsoleLogIdentitySource.ACCOUNT),)


def test_account_search_matches_names_only_among_visible_accounts(sqlite_session: Session) -> None:
    visible = Account(name="Dana Visible", email=f"{uuid4()}@example.com")
    hidden = Account(name="Dana Hidden", email=f"{uuid4()}@example.com")
    sqlite_session.add_all([visible, hidden])
    sqlite_session.commit()

    matches = _search(sqlite_session, "dana", visible_accounts=[visible])

    assert matches == (ConsoleLogIdentity(visible.id, "Dana Visible", ConsoleLogIdentitySource.ACCOUNT),)


@pytest.mark.parametrize(("fallback", "expected_label"), [(False, ""), (True, "id")])
def test_blank_end_user_labels_fall_back_to_the_id_only_when_requested(
    sqlite_session: Session, fallback: bool, expected_label: str
) -> None:
    end_user = _end_user("")
    sqlite_session.add(end_user)
    sqlite_session.commit()

    matches = _search(sqlite_session, end_user.id, visible_end_users=[end_user], fallback_to_end_user_id=fallback)

    label = end_user.id if expected_label == "id" else expected_label
    assert matches == (ConsoleLogIdentity(end_user.id, label, ConsoleLogIdentitySource.END_USER),)


def test_each_identity_type_is_limited_to_twenty_matches(sqlite_session: Session) -> None:
    end_users = [_end_user(f"erin-{index:02}") for index in range(25)]
    accounts = [Account(name=f"Erin {index:02}", email=f"{uuid4()}@example.com") for index in range(25)]
    sqlite_session.add_all([*end_users, *accounts])
    sqlite_session.commit()

    matches = _search(sqlite_session, "erin", visible_end_users=end_users, visible_accounts=accounts)

    assert len(_end_user_ids(matches)) == 20
    account_labels = [identity.label for identity in matches if identity.source == ConsoleLogIdentitySource.ACCOUNT]
    assert account_labels == [f"Erin {index:02}" for index in range(20)]
