"""Query trial app eligibility and record account usage in independent sessions."""

import logging
from collections.abc import Generator, Sequence, Set
from contextlib import contextmanager
from typing import override

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from models.account import Account
from models.agent import APP_BACKED_AGENT_SOURCES, Agent, AgentConfigSnapshot, AgentScope, AgentStatus
from models.model import AccountTrialAppRecord, App, AppMode, TrialApp
from repositories.app.availability import available_app
from services.account_errors import AccountNotFoundError
from services.app_definition_query_service import AppDefinitionUnavailableError, AppExecutionUnavailableError
from services.recommended_app_query_service import TrialAppQuery
from services.trial_app_access_service import (
    TrialAppAccessQuery,
    TrialAppAccessSnapshot,
    TrialAppRef,
    TrialAppUnavailableError,
    TrialAppUsageLimitExceededError,
)
from services.trial_app_usage import TrialAppUsage, TrialReservation

logger = logging.getLogger(__name__)


class TrialAppRepository(TrialAppQuery, TrialAppAccessQuery, TrialAppUsage):
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory: sessionmaker[Session] = session_factory

    @override
    def existing_ids(self, app_ids: Sequence[str]) -> Set[str]:
        if not app_ids:
            return frozenset()

        runnable_agent_exists = (
            select(Agent.id)
            .join(
                AgentConfigSnapshot,
                and_(
                    AgentConfigSnapshot.tenant_id == Agent.tenant_id,
                    AgentConfigSnapshot.agent_id == Agent.id,
                    AgentConfigSnapshot.id == Agent.active_config_snapshot_id,
                ),
            )
            .where(
                Agent.tenant_id == App.tenant_id,
                Agent.status == AgentStatus.ACTIVE,
                or_(
                    and_(
                        Agent.app_id == App.id,
                        Agent.scope == AgentScope.ROSTER,
                        Agent.source.in_(APP_BACKED_AGENT_SOURCES),
                    ),
                    Agent.backing_app_id == App.id,
                ),
                workflow_callable_active_snapshot_filter(),
            )
            .correlate(App)
            .exists()
        )
        query = (
            select(TrialApp.app_id)
            .outerjoin(App, App.id == TrialApp.app_id)
            .where(
                TrialApp.app_id.in_(app_ids),
                or_(
                    App.id.is_(None),
                    and_(available_app(), or_(App.mode != AppMode.AGENT, runnable_agent_exists)),
                ),
            )
        )
        with self._session_factory() as session:
            return frozenset(session.scalars(query).all())

    @override
    def resolve(self, *, app_id: str, account_id: str) -> TrialAppAccessSnapshot | None:
        with self._session_factory() as session:
            row = session.execute(
                select(
                    App.id, App.tenant_id, App.mode, TrialApp.trial_limit, AccountTrialAppRecord.count, available_app()
                )
                .select_from(TrialApp)
                .join(App, App.id == TrialApp.app_id)
                .outerjoin(
                    AccountTrialAppRecord,
                    and_(
                        AccountTrialAppRecord.app_id == App.id,
                        AccountTrialAppRecord.account_id == account_id,
                    ),
                )
                .where(TrialApp.app_id == app_id)
            ).one_or_none()
            if row is None:
                return None

            resolved_app_id, tenant_id, app_mode, trial_limit, used_count, available = row
            if not available:
                raise AppExecutionUnavailableError("App unavailable")
            return TrialAppAccessSnapshot(
                app=TrialAppRef(app_id=resolved_app_id, tenant_id=tenant_id, app_mode=app_mode),
                trial_limit=trial_limit,
                used_count=used_count,
            )

    @contextmanager
    def generation_context(self, app: TrialAppRef, account_id: str) -> Generator[tuple[App, Account, Session]]:
        """Recheck admitted App availability and detach inputs before opening the runtime write session."""
        with self._session_factory(expire_on_commit=False) as read_session:
            target = read_session.execute(
                select(App, available_app()).where(App.id == app.app_id, App.tenant_id == app.tenant_id)
            ).one_or_none()
            if target is None:
                raise AppDefinitionUnavailableError(f"App {app.app_id} no longer exists in tenant {app.tenant_id}")
            app_model, available = target
            if not available:
                raise AppExecutionUnavailableError("App unavailable")
            if app_model.mode != app.app_mode:
                raise AppDefinitionUnavailableError(
                    f"App {app.app_id} mode changed from {app.app_mode} to {app_model.mode} after admission"
                )
            account = read_session.get(Account, account_id)
            if account is None:
                raise AccountNotFoundError(f"Account {account_id} no longer exists")

        with self._session_factory(expire_on_commit=False) as session:
            yield app_model, account, session
            session.commit()

    @override
    @contextmanager
    def reserve(self, *, app_id: str, account_id: str) -> Generator[TrialReservation]:
        """Serialize first use on the listing. Release all locks before the model call.

        The conditional increment also acquires SQLite's writer lock before checking
        for a missing counter. An unrecorded first use is allowed at a zero limit.
        A failed refund must preserve an in-flight operation error. On cancellation
        alone, the caller needs to know if the refund failed.
        """
        usage = AccountTrialAppRecord
        owner = (usage.app_id == app_id, usage.account_id == account_id)
        with self._session_factory.begin() as session:
            limit = session.scalar(select(TrialApp.trial_limit).where(TrialApp.app_id == app_id).with_for_update())
            if limit is None:
                raise TrialAppUnavailableError()
            connection = session.connection()
            result = connection.execute(update(usage).where(*owner, usage.count < limit).values(count=usage.count + 1))
            if not result.rowcount:
                if session.scalar(select(usage.id).where(*owner).with_for_update()) is not None:
                    raise TrialAppUsageLimitExceededError()
                session.add(AccountTrialAppRecord(app_id=app_id, account_id=account_id, count=1))

        def refund() -> None:
            # Preserve concurrent successes and restore the first-use allowance.
            with self._session_factory.begin() as session:
                connection = session.connection()
                connection.execute(update(usage).where(*owner, usage.count > 0).values(count=usage.count - 1))
                connection.execute(delete(usage).where(*owner, usage.count == 0))

        reservation = TrialReservation()
        try:
            yield reservation
        except BaseException:
            try:
                refund()
            except Exception as exc:
                # The exception chain can include private provider diagnostics.
                logger.log(
                    logging.ERROR,
                    "Trial quota refund failed (%s)",
                    type(exc).__name__,
                    extra={"attributes": {"app_id": app_id, "account_id": account_id}},
                )
            raise
        if reservation.cancelled:
            refund()
