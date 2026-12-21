from datetime import datetime

import pytest
from click.testing import CliRunner
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from commands.account import backfill_account_normalized_email, reset_email, reset_password
from extensions.ext_application_services import ApplicationServices
from models.account import Account, AccountStatus
from services.account_email import normalize_email


def _raise_keyboard_interrupt(*_args: object, **_kwargs: object) -> None:
    raise KeyboardInterrupt


def test_reset_password_does_not_swallow_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    account_application_services: ApplicationServices,
) -> None:
    sqlite_session.add(Account(name="Command User", email="a@example.com"))
    sqlite_session.commit()
    monkeypatch.setattr("commands.account.application_services", lambda: account_application_services)
    monkeypatch.setattr("commands.account.valid_password", _raise_keyboard_interrupt)

    result = CliRunner().invoke(
        reset_password,
        ["--email", "a@example.com", "--new-password", "whatever", "--password-confirm", "whatever"],
    )

    assert not isinstance(result.exception, SystemExit) or result.exception.code != 0
    assert "Invalid password" not in result.output


def test_reset_email_does_not_swallow_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    account_application_services: ApplicationServices,
) -> None:
    sqlite_session.add(Account(name="Command User", email="a@example.com"))
    sqlite_session.commit()
    monkeypatch.setattr("commands.account.application_services", lambda: account_application_services)
    monkeypatch.setattr("commands.account.email_validate", _raise_keyboard_interrupt)

    result = CliRunner().invoke(
        reset_email,
        ["--email", "a@example.com", "--new-email", "b@example.com", "--email-confirm", "b@example.com"],
    )

    assert not isinstance(result.exception, SystemExit) or result.exception.code != 0
    assert "Invalid email" not in result.output


@pytest.mark.parametrize(
    ("new_email", "message", "stored_email"),
    [
        ("JohnDoe+ops@gmail.com", "Email already in use", "a@example.com"),
        ("b@example.com", "Email updated successfully", "b@example.com"),
    ],
)
def test_reset_email_refuses_an_address_another_account_holds(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    account_application_services: ApplicationServices,
    new_email: str,
    message: str,
    stored_email: str,
) -> None:
    sqlite_session.add(Account(name="Command User", email="a@example.com", normalized_email="a@example.com"))
    sqlite_session.add(Account(name="Other", email="john.doe@gmail.com", normalized_email="johndoe@gmail.com"))
    sqlite_session.commit()
    monkeypatch.setattr("commands.account.application_services", lambda: account_application_services)

    result = CliRunner().invoke(
        reset_email, ["--email", "a@example.com", "--new-email", new_email, "--email-confirm", new_email]
    )

    assert message in result.output
    sqlite_session.expire_all()
    assert sqlite_session.scalar(select(Account.email).where(Account.name == "Command User")) == stored_email


def _seed_backfill_accounts(session_factory: sessionmaker[Session]) -> dict[str, str]:
    accounts = {
        "null": Account(name="Null", email="John.Doe@Gmail.com"),
        "wrong": Account(name="Wrong", email="Jane+tag@Outlook.com", normalized_email="jane+tag@outlook.com"),
        "correct": Account(name="Correct", email="alias@example.com", normalized_email="alias@example.com"),
        "duplicate": Account(
            name="Duplicate",
            email="johndoe@gmail.com",
            normalized_email="johndoe@gmail.com",
            status=AccountStatus.BANNED,
        ),
    }
    with session_factory.begin() as session:
        session.add_all(accounts.values())
    return {key: account.id for key, account in accounts.items()}


def _normalized_emails(session_factory: sessionmaker[Session]) -> dict[str, str | None]:
    with session_factory() as session:
        return {row.id: row.normalized_email for row in session.execute(select(Account.id, Account.normalized_email))}


# spec: account-email-identity/dry-run-reports-without-writing
def test_backfill_dry_run_reports_changes_without_writing(sqlite_session_factory: sessionmaker[Session]) -> None:
    _seed_backfill_accounts(sqlite_session_factory)
    before = _normalized_emails(sqlite_session_factory)

    result = CliRunner().invoke(backfill_account_normalized_email, ["--batch-size", "2"])

    assert result.exit_code == 0, result.output
    assert "Dry run: scanned 4 account(s); 2 would change." in result.output
    assert _normalized_emails(sqlite_session_factory) == before


# spec: account-email-identity/apply-recomputes-every-account-and-is-idempotent
def test_backfill_apply_recomputes_every_row_and_is_idempotent(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    ids = _seed_backfill_accounts(sqlite_session_factory)

    first = CliRunner().invoke(backfill_account_normalized_email, ["--apply", "--batch-size", "2"])
    second = CliRunner().invoke(backfill_account_normalized_email, ["--apply", "--batch-size", "2"])

    assert first.exit_code == 0, first.output
    assert "Scanned 4 account(s). Updated 2. Skipped 0" in first.output
    assert _normalized_emails(sqlite_session_factory) == {
        ids["null"]: "johndoe@gmail.com",
        ids["wrong"]: "jane@outlook.com",
        ids["correct"]: "alias@example.com",
        ids["duplicate"]: "johndoe@gmail.com",
    }
    assert second.exit_code == 0, second.output
    assert "Scanned 4 account(s). Updated 0. Skipped 0" in second.output


def test_backfill_apply_keeps_updated_at(sqlite_session_factory: sessionmaker[Session]) -> None:
    updated_at = datetime(2024, 1, 2, 3, 4, 5)
    account = Account(name="Old", email="Old.Row@Example.com")
    with sqlite_session_factory.begin() as session:
        session.add(account)
    with sqlite_session_factory.begin() as session:
        session.execute(update(Account).where(Account.id == account.id).values(updated_at=updated_at))

    result = CliRunner().invoke(backfill_account_normalized_email, ["--apply"])

    assert result.exit_code == 0, result.output
    with sqlite_session_factory() as session:
        row = session.get(Account, account.id)
        assert row is not None
        assert row.normalized_email == "old.row@example.com"
        assert row.updated_at == updated_at


# spec: account-email-identity/duplicate-groups-are-reported
def test_backfill_dry_run_reports_only_stored_duplicate_groups(sqlite_session_factory: sessionmaker[Session]) -> None:
    _seed_backfill_accounts(sqlite_session_factory)

    result = CliRunner().invoke(backfill_account_normalized_email, [])

    assert result.exit_code == 0, result.output
    assert "Found 0 duplicate normalized email group(s) in stored values." in result.output
    assert "join their groups after --apply" in result.output


# spec: account-email-identity/duplicate-groups-are-reported
def test_backfill_apply_reports_duplicate_groups(sqlite_session_factory: sessionmaker[Session]) -> None:
    ids = _seed_backfill_accounts(sqlite_session_factory)

    result = CliRunner().invoke(backfill_account_normalized_email, ["--apply"])

    assert result.exit_code == 0, result.output
    assert "Found 1 duplicate normalized email group(s) in stored values." in result.output
    assert "Duplicate group johndoe@gmail.com:" in result.output
    assert f"id={ids['null']} email=John.Doe@Gmail.com status=active" in result.output
    assert f"id={ids['duplicate']} email=johndoe@gmail.com status=banned" in result.output
    assert "alias@example.com:" not in result.output


# spec: account-email-identity/account-changed-during-the-run-is-skipped
def test_backfill_skips_rows_whose_email_changed_after_being_read(
    monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> None:
    account = Account(name="Racing", email="old@example.com")
    with sqlite_session_factory.begin() as session:
        session.add(account)

    def normalize_during_concurrent_change(email: str) -> str:
        with sqlite_session_factory.begin() as session:
            racing = session.get(Account, account.id)
            assert racing is not None
            racing.email = "new@example.com"
        return normalize_email(email)

    monkeypatch.setattr("commands.account.normalize_email", normalize_during_concurrent_change)

    result = CliRunner().invoke(backfill_account_normalized_email, ["--apply"])

    assert result.exit_code == 0, result.output
    assert "Updated 0. Skipped 1 whose email changed during the backfill." in result.output
    with sqlite_session_factory() as session:
        persisted = session.get(Account, account.id)
        assert persisted is not None
        assert persisted.email == "new@example.com"
        assert persisted.normalized_email is None
