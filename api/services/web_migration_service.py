"""Whole-Guest resource migration after Account Web authentication."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from time import monotonic, sleep
from typing import Protocol
from uuid import UUID

from models.enums import CreatorUserRole
from models.model import AppMode
from repositories.entities.web_execution import EndUserBusyError
from services.app_task_service import AppTaskControlService
from services.end_user_connections.entities import WebConnectionContext
from services.end_user_connections.errors import ConnectionConflictError, ConnectionError, ConnectionIdentityError
from services.web_identity_service import WebIdentityError, WebIdentityService
from services.web_passport_service import (
    WebPassportAccessDeniedError,
    WebPassportAuthenticationRequiredError,
    WebPassportNotFoundError,
    WebPassportService,
    WebPassportTokenGateway,
    WebPassportUnauthorizedError,
)
from services.webapp_access_query_service import WebAppAccessUnavailableError, WebAppQuotaDisabledError

logger = logging.getLogger(__name__)

_RUN_STOP_TIMEOUT_SECONDS = 5.0
_RUN_STOP_POLL_INTERVAL_SECONDS = 0.1


@dataclass(frozen=True)
class GuestMigrationSource:
    context: WebConnectionContext
    app_code: str
    app_name: str
    connection_count: int
    conversation_count: int
    app_mode: AppMode


class GuestMigrationStore(Protocol):
    def get_claim_source(self, *, app_code: str, app_id: str, end_user_id: str) -> GuestMigrationSource | None: ...

    def active_task_ids(self, source: GuestMigrationSource) -> tuple[str | None, ...]: ...

    def claim_guest(self, source: GuestMigrationSource, *, account_end_user_id: str) -> MigrationCounts: ...


@dataclass(frozen=True)
class MigrationCounts:
    connections: int
    conversations: int


@dataclass(frozen=True)
class ConnectionClaimResult:
    index: int
    app_code: str
    access_token: str
    claimed_connections: int
    claimed_conversations: int
    stop_requested_runs: int


class ConnectionClaimUnavailableError(ConnectionError):
    def __init__(self) -> None:
        super().__init__("Guest migration is temporarily unavailable. Please retry.")


class GuestMigrationNotReadyError(ConnectionError):
    def __init__(self) -> None:
        super().__init__("Guest runs are still stopping. Retry the migration.")


@dataclass(frozen=True)
class ConnectionClaimFailure:
    index: int
    error: (
        ConnectionIdentityError
        | EndUserBusyError
        | ConnectionConflictError
        | ConnectionClaimUnavailableError
        | GuestMigrationNotReadyError
        | WebPassportUnauthorizedError
        | WebAppQuotaDisabledError
        | WebPassportNotFoundError
        | WebPassportAuthenticationRequiredError
        | WebPassportAccessDeniedError
    )


class ConnectionClaimPreflightError(ConnectionError):
    def __init__(self, failures: Sequence[ConnectionClaimFailure]) -> None:
        super().__init__("Guest migration preflight failed. No resources were transferred.")
        self.failures = tuple(failures)


class WebMigrationService:
    def __init__(
        self,
        *,
        store: GuestMigrationStore,
        passports: WebPassportService,
        tokens: WebPassportTokenGateway,
        identities: WebIdentityService,
        tasks: AppTaskControlService,
    ) -> None:
        self._store = store
        self._passports = passports
        self._tokens = tokens
        self._identities = identities
        self._tasks = tasks

    def _source(self, passport: str) -> GuestMigrationSource:
        try:
            claims = self._tokens.verify(passport)
        except WebPassportUnauthorizedError as exc:
            raise ConnectionIdentityError() from exc
        # Account and Enterprise SSO Passports are not anonymous browser identities.
        if claims.get("sub") != "Web API Passport" or claims.get("token_source") is not None:
            raise ConnectionIdentityError()
        app_code, app_id, end_user_id = (claims.get(key) for key in ("app_code", "app_id", "end_user_id"))
        if not isinstance(app_code, str) or not app_code:
            raise ConnectionIdentityError()
        if not isinstance(app_id, str) or not isinstance(end_user_id, str):
            raise ConnectionIdentityError()
        try:
            UUID(app_id)
            UUID(end_user_id)
        except ValueError as exc:
            raise ConnectionIdentityError() from exc
        source = self._store.get_claim_source(app_code=app_code, app_id=app_id, end_user_id=end_user_id)
        if source is None:
            raise WebPassportNotFoundError()
        return source

    def claimable_passports(self, passports: Sequence[str]) -> list[tuple[int, GuestMigrationSource]]:
        result: list[tuple[int, GuestMigrationSource]] = []
        seen: set[WebConnectionContext] = set()
        for index, passport in enumerate(passports):
            try:
                source = self._source(passport)
            except (ConnectionIdentityError, WebPassportNotFoundError):
                continue
            if source.context in seen:
                continue
            seen.add(source.context)
            result.append((index, source))
        return result

    def _stop_guest_runs(self, source: GuestMigrationSource, *, deadline: float) -> int:
        """Stop tracked runs within the shared deadline; Chatbot uses snapshot transfer.

        Return accepted Workflow/Chatflow stop requests without changing ownership.
        Chatbot returns zero immediately and relies on transactional actor checks.
        """
        if source.app_mode == AppMode.CHAT:
            return 0
        requested: set[str] = set()
        pending = self._store.active_task_ids(source)
        while pending:
            if any(task_id is None for task_id in pending):
                logger.warning("Cannot cancel Guest Runs without task IDs, app_id=%s", source.context.app_id)
                raise ConnectionClaimUnavailableError()
            for task_id in pending:
                assert task_id is not None
                if task_id in requested:
                    continue
                accepted = self._tasks.stop_workflow_task(
                    tenant_id=source.context.tenant_id,
                    app_id=source.context.app_id,
                    task_id=task_id,
                    app_mode=source.app_mode,
                    owner=(CreatorUserRole.END_USER, source.context.end_user_id),
                )
                if not accepted and task_id in self._store.active_task_ids(source):
                    logger.warning("Guest Run cancellation was rejected, task_id=%s", task_id)
                    raise ConnectionClaimUnavailableError()
                if accepted:
                    requested.add(task_id)
            pending = self._store.active_task_ids(source)
            if pending:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise GuestMigrationNotReadyError()
                sleep(min(_RUN_STOP_POLL_INTERVAL_SECONDS, remaining))
        return len(requested)

    def claim(
        self, passports: Sequence[str], *, access_token: str
    ) -> list[ConnectionClaimResult | ConnectionClaimFailure]:
        # Authenticate the shared Account before any item can change ownership.
        try:
            identity = self._identities.resolve_login(self._tokens.verify(access_token))
        except WebIdentityError as exc:
            raise WebPassportUnauthorizedError("Account login required.") from exc
        if identity.token_source != "webapp_account_login" or identity.account_id is None:
            raise WebPassportUnauthorizedError("Account Web login required.")
        failures: list[ConnectionClaimFailure] = []
        for index, token in enumerate(passports):
            try:
                source = self._source(token)
                self._passports.authorize_account(app_code=source.app_code, access_token=access_token)
            except (
                WebAppQuotaDisabledError,
                EndUserBusyError,
                ConnectionConflictError,
                ConnectionIdentityError,
                WebPassportUnauthorizedError,
                WebPassportNotFoundError,
                WebPassportAuthenticationRequiredError,
                WebPassportAccessDeniedError,
            ) as exc:
                failures.append(ConnectionClaimFailure(index, exc))
            except WebAppAccessUnavailableError:
                raise ConnectionClaimUnavailableError() from None
            except Exception as exc:
                logger.exception("Connection Claim preflight failed for candidate %s", index)
                raise ConnectionClaimUnavailableError() from exc
        if failures:
            raise ConnectionClaimPreflightError(failures)

        # Bound the readiness window across the whole batch, rather than waiting
        # up to the full timeout for each of its 50 possible Passports.
        deadline = monotonic() + _RUN_STOP_TIMEOUT_SECONDS
        results: list[ConnectionClaimResult | ConnectionClaimFailure] = []
        for index, token in enumerate(passports):
            try:
                # Preflight holds no cross-App locks; reconstruct current authority before each transfer.
                source = self._source(token)
                passport = self._passports.issue_for_account(app_code=source.app_code, access_token=access_token)
                claims = self._tokens.verify(passport.access_token)
                target_id = claims.get("end_user_id")
                if claims.get("app_id") != source.context.app_id or not isinstance(target_id, str):
                    raise ConnectionIdentityError()
                stop_requested = self._stop_guest_runs(source, deadline=deadline)
                counts = self._store.claim_guest(source, account_end_user_id=target_id)
                results.append(
                    ConnectionClaimResult(
                        index,
                        source.app_code,
                        passport.access_token,
                        counts.connections,
                        counts.conversations,
                        stop_requested,
                    )
                )
            except (
                EndUserBusyError,
                ConnectionClaimUnavailableError,
                GuestMigrationNotReadyError,
                WebAppQuotaDisabledError,
                ConnectionIdentityError,
                ConnectionConflictError,
                WebPassportUnauthorizedError,
                WebPassportNotFoundError,
                WebPassportAuthenticationRequiredError,
                WebPassportAccessDeniedError,
            ) as exc:
                results.append(ConnectionClaimFailure(index, exc))
            except WebAppAccessUnavailableError:
                results.append(ConnectionClaimFailure(index, ConnectionClaimUnavailableError()))
            except Exception:
                # A failed item must not discard results of independently committed items.
                logger.exception("Connection Claim failed for candidate %s", index)
                results.append(ConnectionClaimFailure(index, ConnectionClaimUnavailableError()))
        return results
