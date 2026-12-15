"""SQLAlchemy repository for account invitation activation."""

from typing import override

from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from enums.account import TenantAccountJoinStatus
from libs.datetime_utils import naive_utc_now
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from services.account_activation_service import AccountActivationRepository, ActivationCommitOutcomeUnknownError
from services.entities.account_activation_entities import (
    AccountInvitation,
    AccountSetup,
    ActivationPersistenceResult,
    InvitationToken,
)


class SQLAlchemyAccountActivationRepository(AccountActivationRepository):
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def resolve(self, invitation: InvitationToken) -> AccountInvitation | None:
        """Resolve a matching token; a disabled membership makes even an unconsumed link ineligible."""
        with self._session_factory() as session:
            tenant = session.scalar(
                select(Tenant).where(
                    Tenant.id == invitation.workspace_id,
                    Tenant.status == TenantStatus.NORMAL,
                )
            )
            if tenant is None:
                return None

            account = session.scalar(
                select(Account).where(
                    Account.id == invitation.account_id,
                    Account.email == invitation.email,
                )
            )
            if account is None:
                return None

            membership_status = session.scalar(
                select(TenantAccountJoin.status).where(
                    TenantAccountJoin.tenant_id == tenant.id,
                    TenantAccountJoin.account_id == account.id,
                )
            )
            if membership_status == TenantAccountJoinStatus.DISABLED:
                return None

            return AccountInvitation(
                account_id=account.id,
                account_email=account.email,
                account_status=account.status.value,
                workspace_id=tenant.id,
                workspace_name=tenant.name,
                role=invitation.role,
                requires_setup=invitation.requires_setup,
                membership_exists=membership_status is not None,
            )

    @override
    def activate(
        self,
        invitation: AccountInvitation,
        *,
        role: str,
        setup: AccountSetup | None,
        create_membership: bool = True,
    ) -> ActivationPersistenceResult | None:
        """Accept a validated invitation and initialize the account in one transaction.

        Completing membership does not create a workspace or change Builder history.
        Without setup, preserve the profile and advance only an uninitialized account.
        Missing accounts, workspaces, or required memberships leave state unchanged. The
        workspace and membership row locks serialize invitation acceptance with seat
        disablement on subscription downgrade.
        """
        with self._session_factory() as session:
            tenant_id = session.scalar(
                select(Tenant.id)
                .where(
                    Tenant.id == invitation.workspace_id,
                    Tenant.status == TenantStatus.NORMAL,
                )
                .with_for_update()
            )
            if tenant_id is None:
                return None
            account = session.scalar(
                select(Account)
                .where(
                    Account.id == invitation.account_id,
                    Account.email == invitation.account_email,
                )
                .with_for_update()
            )
            if account is None:
                return None

            membership = session.scalar(
                select(TenantAccountJoin)
                .where(TenantAccountJoin.tenant_id == tenant_id, TenantAccountJoin.account_id == account.id)
                .with_for_update()
            )
            membership_created = membership is None
            if membership is None:
                if not create_membership:
                    return None
                membership = TenantAccountJoin(
                    tenant_id=tenant_id,
                    account_id=account.id,
                    role=TenantAccountRole(role),
                )
                session.add(membership)
            elif membership.status != TenantAccountJoinStatus.ACTIVE:
                return None

            if setup is not None:
                account.name = setup.name
                account.interface_language = setup.interface_language
                account.timezone = setup.timezone
                account.interface_theme = "light"
            if setup is not None or account.status == AccountStatus.UNINITIALIZED:
                account.status = AccountStatus.ACTIVE
                account.initialized_at = naive_utc_now()

            session.execute(
                update(TenantAccountJoin)
                .where(
                    TenantAccountJoin.account_id == account.id,
                    TenantAccountJoin.tenant_id != tenant_id,
                )
                .values(current=False)
            )
            membership.current = True
            membership.last_opened_at = naive_utc_now()

            # Flush failures happen before COMMIT and therefore have a known
            # rollback outcome. Only a connection loss while COMMIT is in
            # flight is ambiguous to the caller.
            session.flush()
            try:
                session.commit()
            except DBAPIError as error:
                if not error.connection_invalidated:
                    session.rollback()
                    raise
                raise ActivationCommitOutcomeUnknownError from error
            except Exception:
                session.rollback()
                raise

            return ActivationPersistenceResult(membership_created=membership_created)
