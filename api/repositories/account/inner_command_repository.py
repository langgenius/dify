"""SQLAlchemy inner command repository for the account domain (parallel to user-facing repository)."""

from __future__ import annotations

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account, AccountIntegrate, AccountStatus, TenantAccountJoin
from models.human_input_v2 import ContactSubjectType, HumanInputContactIdentity
from repositories.account.inner_query_repository import _to_record
from services.account.inner_command_service import (
    InnerAccountCreateInput,
    InnerAccountEmailConflictError,
    InnerAccountNotFoundError,
    InnerAccountUpdateInput,
)
from services.account.inner_query_service import InnerAccountRecord


def _email_conflict_exists(session: Session, email: str, *, exclude_account_id: str | None = None) -> bool:
    normalized = email.strip().lower()
    email_predicate = or_(
        Account.email == email,
        Account.normalized_email == normalized,
        and_(Account.normalized_email.is_(None), func.lower(Account.email) == normalized),
    )
    stmt = select(Account.id).where(email_predicate)
    if exclude_account_id is not None:
        stmt = stmt.where(Account.id != exclude_account_id)
    return session.scalar(stmt.limit(1)) is not None


class SQLAlchemyInnerAccountCommandRepository:
    """SQLAlchemy implementation of ``InnerAccountCommandRepository``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create(self, data: InnerAccountCreateInput) -> InnerAccountRecord:
        """Atomically insert ``Account`` and ``HumanInputContactIdentity`` in one transaction.

        Preconditions:
            ``data.status`` is a valid ``AccountStatus`` value and ``data.email`` is unused.
        Postconditions:
            Commits both rows and returns the mapped ``InnerAccountRecord``; raises
            ``InnerAccountEmailConflictError`` if another account holds the email.
        """
        normalized_email = data.email.strip().lower()
        with self._session_factory.begin() as session:
            if _email_conflict_exists(session, data.email):
                raise InnerAccountEmailConflictError("account email already exists")

            account = Account(
                name=data.name,
                email=data.email,
                normalized_email=normalized_email,
                password=data.password,
                password_salt=data.password_salt,
                interface_language=data.interface_language,
                interface_theme=data.interface_theme,
                timezone=data.timezone,
                status=AccountStatus(data.status),
            )
            session.add(account)
            session.flush()
            session.add(
                HumanInputContactIdentity(
                    subject_type=ContactSubjectType.ACCOUNT,
                    account_id=account.id,
                )
            )
            session.flush()
            session.refresh(account)
            return _to_record(account)

    def update(self, account_id: str, data: InnerAccountUpdateInput) -> InnerAccountRecord:
        """Update non-None fields of ``Account`` inside one transaction.

        Preconditions:
            ``account_id`` exists in ``accounts``.
        Postconditions:
            Persists updated fields and returns ``InnerAccountRecord``; raises
            ``InnerAccountNotFoundError`` or ``InnerAccountEmailConflictError`` on failure.
        """
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id)
            if account is None:
                raise InnerAccountNotFoundError("account not found")

            if data.email is not None:
                if _email_conflict_exists(session, data.email, exclude_account_id=account_id):
                    raise InnerAccountEmailConflictError("account email already exists")
                account.email = data.email
                account.normalized_email = data.email.strip().lower()
            if data.name is not None:
                account.name = data.name
            if data.status is not None:
                account.status = AccountStatus(data.status)
            if data.password is not None:
                account.password = data.password
            if data.password_salt is not None:
                account.password_salt = data.password_salt
            if data.interface_language is not None:
                account.interface_language = data.interface_language
            if data.timezone is not None:
                account.timezone = data.timezone

            session.flush()
            session.refresh(account)
            return _to_record(account)

    def delete(self, account_id: str) -> None:
        """Delete ``Account`` plus its ``TenantAccountJoin`` and ``AccountIntegrate`` rows atomically.

        Preconditions:
            ``account_id`` exists in ``accounts``.
        Postconditions:
            All matching rows are deleted in a single transaction; raises
            ``InnerAccountNotFoundError`` if the account is absent.
        """
        with self._session_factory.begin() as session:
            account = session.get(Account, account_id)
            if account is None:
                raise InnerAccountNotFoundError("account not found")

            session.execute(delete(TenantAccountJoin).where(TenantAccountJoin.account_id == account_id))
            session.execute(delete(AccountIntegrate).where(AccountIntegrate.account_id == account_id))
            session.delete(account)
