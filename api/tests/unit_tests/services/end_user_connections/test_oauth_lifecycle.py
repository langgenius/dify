import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
from threading import Event
from uuid import uuid4

import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from clients.plugin.auth_entities import AuthReasonCode, CredentialCheckResult, OAuthRevokeStatus
from clients.plugin.errors import PluginNotImplementedError
from constants.end_user_connections import ConnectionCredentialStatus, CredentialCheckStatus
from core.plugin.entities.plugin_daemon import CredentialType
from models.account import Account, AccountStatus
from models.end_user_connection import EndUserConnection
from models.model import EndUser
from models.tools import ToolOAuthTenantClient
from services.end_user_connections.errors import (
    ConnectionCheckUnavailableError,
    ConnectionConflictError,
    ConnectionIdentityError,
    ConnectionNotFoundError,
    ConnectionReauthorizationRequiredError,
)
from services.end_user_connections.oauth_lifecycle import OAuthRefreshResult
from tests.helpers.end_user_oauth import OAuthHarness, make_oauth_harness


@pytest.fixture
def harness(sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> OAuthHarness:
    return make_oauth_harness(sqlite_session_factory, monkeypatch)


def create(harness: OAuthHarness, *, expired: bool) -> str:
    connection = harness.finish(harness.start())
    if expired:
        with harness.base.sessions.begin() as session:
            session.execute(
                sa.update(EndUserConnection)
                .where(EndUserConnection.id == connection.id)
                .values(expires_at=datetime(2000, 1, 1))
            )
    return connection.id


def test_check_refreshes_and_preserves_refresh_token_identity_and_activity(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=True)
    before = harness.base.repository.find(harness.base.context, connection_id)
    assert before is not None
    result = harness.base.service.check_connection_result(
        harness.base.context, connection_id, connection_revision=harness.base.connection_revision
    )
    assert result.view.check.status == "valid"
    assert result.view.credential_status == ConnectionCredentialStatus.CONNECTED
    assert harness.base.auth.credential_types == [CredentialType.OAUTH2]
    assert len(harness.handler.refreshes) == 1
    record = harness.base.repository.find(harness.base.context, connection_id)
    assert record is not None
    assert record.access.revision == before.access.revision + 1
    assert record.summary.expires_at == datetime(2033, 5, 18, 3, 33, 20)
    assert record.summary.last_active_at == before.summary.last_active_at
    assert record.summary.account_label == before.summary.account_label
    assert record.summary.account_label == "alice@example.com"
    assert record.access.oauth_client == before.access.oauth_client
    assert harness.base.cipher.decrypt(harness.base.context.tenant_id, record.encrypted_credentials) == {
        "access_token": "new-access-secret",
        "refresh_token": "refresh-secret",
    }
    assert "secret" not in result.view.model_dump_json()


@pytest.mark.parametrize("status", ["valid", "invalid", "unsupported", "temporarily_unavailable"])
def test_check_updates_only_definitive_status_without_touching_activity(harness: OAuthHarness, status: str) -> None:
    connection_id = create(harness, expired=False)
    before = harness.base.repository.find(harness.base.context, connection_id)
    assert before is not None
    harness.base.auth.result = CredentialCheckResult.model_validate(
        {"status": status, "reason_code": None, "retryable": False, "checked_at": 1}
    )
    result = harness.base.service.check_connection_result(
        harness.base.context, connection_id, connection_revision=harness.base.connection_revision
    )
    expected = ConnectionCredentialStatus.INVALID if status == "invalid" else ConnectionCredentialStatus.CONNECTED
    assert result.view.credential_status == expected
    record = harness.base.repository.find(harness.base.context, connection_id)
    assert record is not None
    assert record.access.revision == before.access.revision + (status == "invalid")
    assert record.summary.last_active_at == before.summary.last_active_at
    assert record.encrypted_credentials == before.encrypted_credentials
    assert harness.handler.refreshes == []


@pytest.mark.parametrize("failure", ["network", "empty", "unsupported"])
def test_failed_refresh_distinguishes_temporary_failures_from_unrefreshable_expiry(
    harness: OAuthHarness, failure: str
) -> None:
    connection_id = create(harness, expired=True)
    before = harness.base.repository.find(harness.base.context, connection_id)
    assert before is not None
    if failure == "network":
        harness.handler.refresh_error = ValueError("private-provider-secret")
    elif failure == "empty":
        harness.handler.refresh_result = harness.handler.refresh_result.model_copy(update={"credentials": {}})
    else:
        outer = ValueError("private-provider-secret")
        outer.__context__ = PluginNotImplementedError("unsupported-secret")
        harness.handler.refresh_error = outer
    result = harness.base.service.check_connection_result(
        harness.base.context, connection_id, connection_revision=harness.base.connection_revision
    )
    assert result.view.check.status == ("invalid" if failure == "unsupported" else "temporarily_unavailable")
    record = harness.base.repository.find(harness.base.context, connection_id)
    assert record is not None
    assert record.encrypted_credentials == before.encrypted_credentials
    assert record.summary.expires_at == before.summary.expires_at
    assert record.summary.last_active_at == before.summary.last_active_at
    assert record.access.revision == before.access.revision + (failure == "unsupported")
    assert "secret" not in result.view.model_dump_json()


def test_rotated_refresh_token_is_saved_even_when_check_temporarily_fails(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=True)
    harness.handler.refresh_result = harness.handler.refresh_result.model_copy(
        update={
            "credentials": {"access_token": "rotated-access", "refresh_token": "rotated-refresh"},
            "metadata": {"email": "ab@example.com"},
        }
    )
    harness.base.auth.check_error = httpx.ConnectError("private-token")
    result = harness.base.service.check_connection_result(
        harness.base.context, connection_id, connection_revision=harness.base.connection_revision
    )
    assert result.view.check.status == "temporarily_unavailable"
    record = harness.base.repository.find(harness.base.context, connection_id)
    assert record is not None
    assert record.access.revision == 2
    assert record.summary.account_label == "ab@example.com"
    with harness.base.sessions() as session:
        assert (
            session.scalar(sa.select(EndUserConnection.account_label).where(EndUserConnection.id == connection_id))
            == "ab@example.com"
        )
    assert (
        harness.base.cipher.decrypt(harness.base.context.tenant_id, record.encrypted_credentials)["refresh_token"]
        == "rotated-refresh"
    )


def test_remote_expiry_without_local_expiration_refreshes_once(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=False)
    with harness.base.sessions.begin() as session:
        session.execute(
            sa.update(EndUserConnection).where(EndUserConnection.id == connection_id).values(expires_at=None)
        )
    harness.base.auth.result = CredentialCheckResult(
        status=CredentialCheckStatus.INVALID,
        reason_code=AuthReasonCode.CREDENTIAL_EXPIRED,
        retryable=False,
        checked_at=1,
    )
    result = harness.base.service.check_connection_result(
        harness.base.context, connection_id, connection_revision=harness.base.connection_revision
    )
    assert result.view.credential_status == ConnectionCredentialStatus.INVALID
    assert len(harness.handler.refreshes) == 1
    assert len(harness.base.auth.calls) == 2


def test_successful_refresh_repairs_invalid_status_even_when_check_is_unsupported(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=True)
    with harness.base.sessions.begin() as session:
        session.execute(
            sa.update(EndUserConnection)
            .where(EndUserConnection.id == connection_id)
            .values(status=ConnectionCredentialStatus.INVALID)
        )
    harness.base.auth.check_error = PluginNotImplementedError("private-message")
    result = harness.base.service.check_connection_result(
        harness.base.context, connection_id, connection_revision=harness.base.connection_revision
    )
    assert result.view.check.status == "unsupported"
    assert result.view.credential_status == ConnectionCredentialStatus.CONNECTED


@pytest.mark.parametrize("phase", ["before", "during"])
def test_client_change_requires_reauthorization_without_global_status_mutation(
    harness: OAuthHarness, phase: str
) -> None:
    connection_id = create(harness, expired=True)

    def mutate() -> None:
        with harness.base.sessions.begin() as session:
            session.execute(
                sa.update(ToolOAuthTenantClient)
                .where(ToolOAuthTenantClient.id == harness.client_id)
                .values(encrypted_oauth_params=json.dumps({"client_id": "different-client"}))
            )

    if phase == "before":
        mutate()
    else:
        harness.handler.on_refresh = mutate
    with pytest.raises(ConnectionReauthorizationRequiredError):
        harness.base.service.check_connection_result(
            harness.base.context, connection_id, connection_revision=harness.base.connection_revision
        )
    record = harness.base.repository.find(harness.base.context, connection_id)
    assert record is not None
    assert record.access.revision == 1
    assert record.access.credential_status == ConnectionCredentialStatus.CONNECTED
    assert (
        harness.base.cipher.decrypt(harness.base.context.tenant_id, record.encrypted_credentials)["access_token"]
        == "access-secret"
    )


@pytest.mark.parametrize("change", ["revision", "owner", "deleted", "end_user", "account"])
def test_refresh_cannot_overwrite_identity_or_connection_changes(harness: OAuthHarness, change: str) -> None:
    connection_id = create(harness, expired=True)

    def mutate() -> None:
        with harness.base.sessions.begin() as session:
            if change == "revision":
                session.execute(
                    sa.update(EndUserConnection).where(EndUserConnection.id == connection_id).values(revision=2)
                )
            elif change == "owner":
                session.execute(
                    sa.update(EndUserConnection)
                    .where(EndUserConnection.id == connection_id)
                    .values(account_id=str(uuid4()))
                )
            elif change == "deleted":
                session.execute(sa.delete(EndUserConnection).where(EndUserConnection.id == connection_id))
            elif change == "end_user":
                session.execute(
                    sa.update(EndUser)
                    .where(EndUser.id == harness.base.context.end_user_id)
                    .values(account_id=str(uuid4()))
                )
            else:
                session.execute(
                    sa.update(Account)
                    .where(Account.id == harness.base.context.account_id)
                    .values(status=AccountStatus.BANNED)
                )

    harness.handler.on_refresh = mutate
    with pytest.raises((ConnectionConflictError, ConnectionIdentityError)):
        harness.base.service.check_connection_result(
            harness.base.context, connection_id, connection_revision=harness.base.connection_revision
        )
    with harness.base.sessions() as session:
        row = session.get(EndUserConnection, connection_id)
        assert (
            row is None
            or harness.base.cipher.decrypt(harness.base.context.tenant_id, row.encrypted_credentials)["access_token"]
            == "access-secret"
        )


@pytest.mark.parametrize("failure", [False, True])
def test_concurrent_checks_share_one_refresh_result(harness: OAuthHarness, failure: bool) -> None:
    connection_id = create(harness, expired=True)
    entered, release = Event(), Event()

    def refresh() -> None:
        entered.set()
        assert release.wait(5)

    harness.handler.on_refresh = refresh
    if failure:
        harness.handler.refresh_error = ValueError("private-provider-message")
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            harness.base.service.check_connection_result,
            harness.base.context,
            connection_id,
            connection_revision=harness.base.connection_revision,
        )
        assert entered.wait(5)
        second = pool.submit(
            harness.base.service.check_connection_result,
            harness.base.context,
            connection_id,
            connection_revision=harness.base.connection_revision,
        )
        try:
            assert harness.flight_joined.wait(5)
        finally:
            release.set()
        first_result, second_result = first.result(timeout=5), second.result(timeout=5)
    assert first_result == second_result
    assert first_result.view.check.status == ("temporarily_unavailable" if failure else "valid")
    assert len(harness.handler.refreshes) == 1
    assert all(
        "access-secret" not in value and "refresh-secret" not in value for value in harness.redis_values.values()
    )
    if failure:
        harness.base.service.check_connection_result(
            harness.base.context, connection_id, connection_revision=harness.base.connection_revision
        )
        assert len(harness.handler.refreshes) == 2


def test_lost_refresh_lease_cannot_persist_remote_result(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=True)

    def lose_lease() -> None:
        key = next(key for key in harness.redis_values if key.startswith("end_user_connection_refresh:"))
        del harness.redis_values[key]

    harness.handler.on_refresh = lose_lease
    with pytest.raises(ConnectionCheckUnavailableError):
        harness.base.service.check_connection_result(
            harness.base.context, connection_id, connection_revision=harness.base.connection_revision
        )
    record = harness.base.repository.find(harness.base.context, connection_id)
    assert record is not None
    assert record.access.revision == 1


@pytest.mark.parametrize("plugin_change", [False, True])
def test_delete_never_dispatches_secrets_to_an_unpinned_plugin(
    harness: OAuthHarness, monkeypatch: pytest.MonkeyPatch, plugin_change: bool
) -> None:
    connection_id = create(harness, expired=False)
    if plugin_change:
        harness.providers.controller.plugin_unique_identifier = "vendor/calendar:9.0@untrusted"

    original = harness.base.repository.find(harness.base.context, connection_id)
    assert original is not None
    assert original.access.oauth_client is not None

    def assert_deleted() -> None:
        assert harness.base.repository.find(harness.base.context, connection_id) is None

    def unavailable_provider(_tenant_id: str, _provider: str) -> None:
        pytest.fail("Revocation must use the original manifest, not the installed Provider.")

    monkeypatch.setattr(harness.providers, "provider", unavailable_provider)
    harness.base.auth.on_revoke = assert_deleted
    harness.base.service.delete_connection(harness.base.context, connection_id)
    assert harness.base.repository.find(harness.base.context, connection_id) is None
    assert harness.base.auth.revocation_artifacts == [original.access.oauth_client.plugin_unique_identifier]
    assert len(harness.base.auth.revocations) == 1


@pytest.mark.parametrize("change", ["missing_client", "changed_client", "disabled_client", "secret_error"])
def test_configuration_and_provider_failures_do_not_prevent_local_delete(
    harness: OAuthHarness, change: str, caplog: pytest.LogCaptureFixture
) -> None:
    connection_id = create(harness, expired=False)
    with harness.base.sessions.begin() as session:
        if change == "missing_client":
            session.execute(sa.delete(ToolOAuthTenantClient).where(ToolOAuthTenantClient.id == harness.client_id))
        elif change == "changed_client":
            session.execute(
                sa.update(ToolOAuthTenantClient)
                .where(ToolOAuthTenantClient.id == harness.client_id)
                .values(encrypted_oauth_params='{"client_id":"different-client"}')
            )
        elif change == "disabled_client":
            session.execute(
                sa.update(ToolOAuthTenantClient)
                .where(ToolOAuthTenantClient.id == harness.client_id)
                .values(enabled=False)
            )
    if change == "secret_error":
        harness.base.cipher.values.clear()
    harness.base.service.delete_connection(harness.base.context, connection_id)
    assert harness.base.repository.find(harness.base.context, connection_id) is None
    assert len(harness.base.auth.revocations) == (1 if change == "disabled_client" else 0)
    assert "private-access-token" not in caplog.text


def test_missing_connection_has_no_remote_side_effect(harness: OAuthHarness) -> None:
    with pytest.raises(ConnectionNotFoundError):
        harness.base.service.delete_connection(harness.base.context, str(uuid4()))
    assert harness.base.auth.revocations == []


def test_expired_refresh_response_is_saved_but_not_reported_as_connected(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=True)
    harness.handler.refresh_result = harness.handler.refresh_result.model_copy(update={"expires_at": 1})
    result = harness.base.service.check_connection_result(
        harness.base.context, connection_id, connection_revision=harness.base.connection_revision
    )
    assert result.view.credential_status == ConnectionCredentialStatus.INVALID
    assert result.view.check.reason_code == "credential_expired"
    assert harness.base.auth.calls == []
    record = harness.base.repository.find(harness.base.context, connection_id)
    assert record is not None
    assert record.access.revision == 2


def test_client_secret_change_during_check_cannot_persist_a_stale_result(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=False)

    def mutate() -> None:
        with harness.base.sessions.begin() as session:
            session.execute(
                sa.update(ToolOAuthTenantClient)
                .where(ToolOAuthTenantClient.id == harness.client_id)
                .values(encrypted_oauth_params='{"client_id":"public-client","client_secret":"replacement"}')
            )

    harness.base.auth.on_check = mutate
    harness.base.auth.result = CredentialCheckResult(
        status=CredentialCheckStatus.INVALID,
        reason_code=AuthReasonCode.CREDENTIAL_REVOKED,
        retryable=False,
        checked_at=1,
    )
    with pytest.raises(ConnectionReauthorizationRequiredError):
        harness.base.service.check_connection_result(
            harness.base.context, connection_id, connection_revision=harness.base.connection_revision
        )
    record = harness.base.repository.find(harness.base.context, connection_id)
    assert record is not None
    assert record.access.revision == 1
    assert record.access.credential_status == ConnectionCredentialStatus.CONNECTED


def test_revocation_never_resolves_another_tenants_client(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=False)
    with harness.base.sessions.begin() as session:
        other = ToolOAuthTenantClient(tenant_id=str(uuid4()), plugin_id="vendor/calendar", provider="calendar")
        other.encrypted_oauth_params = '{"client_id":"public-client","client_secret":"foreign-secret"}'
        session.add(other)
        session.flush()
        session.execute(
            sa.update(EndUserConnection)
            .where(EndUserConnection.id == connection_id)
            .values(oauth_client_configuration_id=other.id)
        )
    harness.base.service.delete_connection(harness.base.context, connection_id)
    assert harness.base.repository.find(harness.base.context, connection_id) is None
    assert harness.base.auth.revocations == []


def test_concurrent_checks_share_refresh_failure(harness: OAuthHarness) -> None:
    connection_id = create(harness, expired=True)
    entered, release = Event(), Event()

    def refresh() -> None:
        entered.set()
        assert release.wait(5)
        with harness.base.sessions.begin() as session:
            session.execute(sa.delete(ToolOAuthTenantClient).where(ToolOAuthTenantClient.id == harness.client_id))

    harness.handler.on_refresh = refresh
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            harness.base.service.check_connection_result,
            harness.base.context,
            connection_id,
            connection_revision=harness.base.connection_revision,
        )
        assert entered.wait(5)
        second = pool.submit(
            harness.base.service.check_connection_result,
            harness.base.context,
            connection_id,
            connection_revision=harness.base.connection_revision,
        )
        try:
            assert harness.flight_joined.wait(5)
        finally:
            release.set()
        for future in (first, second):
            with pytest.raises(ConnectionReauthorizationRequiredError):
                future.result(timeout=5)
    assert len(harness.handler.refreshes) == 1


@pytest.mark.parametrize("change", ["owner", "revision", "client"])
def test_waiter_revalidates_after_shared_refresh(
    harness: OAuthHarness, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    from services.end_user_connection_oauth_adapters import RedisOAuthRefreshSingleFlight

    connection_id = create(harness, expired=True)
    entered, release = Event(), Event()
    original_wait = RedisOAuthRefreshSingleFlight._wait

    def wait(self: RedisOAuthRefreshSingleFlight, key: str, result_key: str, token: str) -> OAuthRefreshResult:
        result = original_wait(self, key, result_key, token)
        with harness.base.sessions.begin() as session:
            if change == "owner":
                session.execute(
                    sa.update(EndUserConnection)
                    .where(EndUserConnection.id == connection_id)
                    .values(account_id=str(uuid4()))
                )
            elif change == "revision":
                session.execute(
                    sa.update(EndUserConnection).where(EndUserConnection.id == connection_id).values(revision=3)
                )
            else:
                session.execute(sa.delete(ToolOAuthTenantClient).where(ToolOAuthTenantClient.id == harness.client_id))
        return result

    monkeypatch.setattr(RedisOAuthRefreshSingleFlight, "_wait", wait)

    def refresh() -> None:
        entered.set()
        assert release.wait(5)

    harness.handler.on_refresh = refresh
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            harness.base.service.check_connection_result,
            harness.base.context,
            connection_id,
            connection_revision=harness.base.connection_revision,
        )
        assert entered.wait(5)
        second = pool.submit(
            harness.base.service.check_connection_result,
            harness.base.context,
            connection_id,
            connection_revision=harness.base.connection_revision,
        )
        try:
            assert harness.flight_joined.wait(5)
        finally:
            release.set()
        # The owner mutation may happen before either caller finishes validation.
        for future in (first, second):
            with suppress(ConnectionConflictError, ConnectionReauthorizationRequiredError):
                future.result(timeout=5)
        with pytest.raises(ConnectionReauthorizationRequiredError if change == "client" else ConnectionConflictError):
            second.result(timeout=5)
    assert len(harness.handler.refreshes) == 1


def test_waiter_timeout_does_not_start_another_refresh(harness: OAuthHarness, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.end_user_connection_oauth_adapters import RedisOAuthRefreshSingleFlight

    connection_id = create(harness, expired=True)
    entered, release = Event(), Event()

    def refresh() -> None:
        entered.set()
        assert release.wait(5)

    harness.handler.on_refresh = refresh
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            harness.base.service.check_connection_result,
            harness.base.context,
            connection_id,
            connection_revision=harness.base.connection_revision,
        )
        assert entered.wait(5)
        monkeypatch.setattr(RedisOAuthRefreshSingleFlight, "_TIMEOUT", 0)
        try:
            with pytest.raises(ConnectionCheckUnavailableError):
                harness.base.service.check_connection_result(
                    harness.base.context, connection_id, connection_revision=harness.base.connection_revision
                )
        finally:
            release.set()
        assert first.result(timeout=5).view.check.status == "valid"
    assert len(harness.handler.refreshes) == 1


@pytest.mark.parametrize("failure", ["manifest_missing", "legacy_grant", "unsupported", "transport_error"])
def test_original_artifact_revoke_is_best_effort_without_fallback(
    harness: OAuthHarness, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    from clients.plugin.auth_entities import OAuthRevokeResult
    from core.plugin.impl.plugin import PluginInstaller

    connection_id = create(harness, expired=False)
    if failure == "manifest_missing":

        def unavailable(*_args: object) -> None:
            raise ValueError("Artifact no longer exists")

        monkeypatch.setattr(PluginInstaller, "fetch_plugin_manifest", unavailable)
    elif failure == "legacy_grant":
        with harness.base.sessions.begin() as session:
            session.execute(
                sa.update(EndUserConnection)
                .where(EndUserConnection.id == connection_id)
                .values(oauth_plugin_unique_identifier=None)
            )
    elif failure == "unsupported":
        harness.base.auth.revoke_result = OAuthRevokeResult(
            status=OAuthRevokeStatus.UNSUPPORTED, reason_code=None, retryable=False
        )
    else:

        def fail() -> None:
            raise ValueError("Private provider failure")

        harness.base.auth.on_revoke = fail
    harness.providers.controller.plugin_unique_identifier = "vendor/calendar:9.0.0@" + "f" * 64
    harness.base.service.delete_connection(harness.base.context, connection_id)
    assert harness.base.repository.find(harness.base.context, connection_id) is None
    assert len(harness.base.auth.revocations) == (1 if failure in {"unsupported", "transport_error"} else 0)
