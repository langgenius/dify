"""Real HTTP -> service -> repository contracts; external providers and dispatch are isolated."""

from datetime import datetime
from typing import Never

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import event, select
from sqlalchemy.exc import StatementError
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from configs.deploy import IMEventTransportMode
from controllers.inner_api import api, bp
from controllers.inner_api.human_input_v2 import contact, im_channel, im_sync
from core.human_input_v2.entities import IMProvider
from core.human_input_v2.im_integration.adapters.entities import (
    CredentialTestFailure,
    CredentialTestFailureKind,
    CredentialTestSuccess,
)
from core.human_input_v2.im_integration.adapters.feishu_lark import FeishuIMProviderAdapter, _FeishuLarkDirectory
from core.human_input_v2.shared import AccountId, ContactId, DirectoryScope, IMIdentityId, IMSyncRunId
from libs.credential_cipher import BoundCredentialCipher, CredentialKeyUnavailableError
from libs.key_providers.deployment_local import LocalDeploymentKeyBackend
from models.account import Account, AccountStatus
from models.human_input_v2 import HumanInputContactIdentity, HumanInputIMChannel
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.human_input_v2.im_identity_repository import IMIdentityObservation, OpaqueProviderPayload
from repositories.human_input_v2.sqlalchemy_contact_repository import SQLAlchemyContactRepository
from repositories.human_input_v2.sqlalchemy_im_channel_repository import DeploymentIMChannelReader
from repositories.human_input_v2.sqlalchemy_im_identity_repository import SQLAlchemyIMIdentityRepository
from services.human_input_v2 import im_channel_service as channel_service
from services.human_input_v2.im_channel_service import DeploymentIMChannelService
from services.human_input_v2.im_contact_sync.service import IMSyncService

type _ApiContext = tuple[FlaskClient, sessionmaker[Session], list[tuple[IMSyncRunId, DirectoryScope]]]

_BASE = "/inner/api/enterprise/human-input/v2"
_HEADERS = {"X-Inner-Api-Key": "test-inner-key"}
_CREDENTIALS = {
    "provider": "feishu",
    "app_id": "app-1",
    "app_secret": "secret-must-never-escape",
    "verification_token": "test-verification-token",
    "encrypt_key": None,
}
_UNCHANGED = {
    "provider": "feishu",
    **{
        field: {"type": "unchanged"}
        for field in (
            "app_id",
            "app_secret",
            "verification_token",
            "encrypt_key",
        )
    },
}


class _Storage:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def load_once(self, filename: str) -> bytes:
        if filename not in self.files:
            raise FileNotFoundError
        return self.files[filename]

    def save_if_absent(self, filename: str, data: bytes) -> bool:
        if filename in self.files:
            return False
        self.files[filename] = data
        return True


@pytest.fixture(scope="module")
def inner_app() -> Flask:
    application = Flask(__name__)
    application.config.update(TESTING=False, RESTX_ERROR_404_HELP=False)
    application.register_blueprint(bp)
    return application


@pytest.fixture
def deployment_cipher() -> BoundCredentialCipher:
    backend = LocalDeploymentKeyBackend(_Storage())
    return backend.bind("test-deployment", backend.provision("test-deployment", None))


@pytest.fixture
def api_context(
    inner_app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    deployment_cipher: BoundCredentialCipher,
) -> _ApiContext:
    monkeypatch.setattr(dify_config, "INNER_API", True)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", "test-inner-key")
    service = DeploymentIMChannelService(sqlite_session_factory, deployment_cipher, IMEventTransportMode.WEBHOOK)
    monkeypatch.setattr(im_channel, "build_deployment_im_channel_service", lambda: service)
    monkeypatch.setattr(
        FeishuIMProviderAdapter, "test_credentials", lambda _: CredentialTestSuccess(IMProvider.FEISHU, "company-1")
    )
    dispatched: list[tuple[IMSyncRunId, DirectoryScope]] = []
    sync = IMSyncService(
        sqlite_session_factory,
        lambda session, _: DeploymentIMChannelReader(session).get(),
        lambda run_id, scope: dispatched.append((run_id, scope)),
        account_query=SQLAlchemyAccountRepository(sqlite_session_factory),
    )
    monkeypatch.setattr(im_sync, "build_im_sync_service", lambda: sync)
    monkeypatch.setattr(contact, "build_im_sync_service", lambda: sync)
    return inner_app.test_client(), sqlite_session_factory, dispatched


def _create(client: FlaskClient) -> dict[str, object]:
    response = client.post(f"{_BASE}/channels", headers=_HEADERS, json={"credentials": _CREDENTIALS})
    assert response.status_code == 200, response.get_json()
    summary = response.get_json()["summary"]
    assert isinstance(summary, dict)
    return summary


def test_channel_webhook_authentication_is_required_for_mutations_and_connection_tests(
    api_context: _ApiContext,
) -> None:
    client, _, dispatched = api_context
    no_auth = {**_CREDENTIALS, "verification_token": None}
    candidate = {"credentials": no_auth}
    created = client.post(f"{_BASE}/channels", headers=_HEADERS, json=candidate)
    assert created.status_code == 400
    assert created.get_json()["code"] == "bad_request"
    assert "Verification Token or Encrypt Key" in created.get_json()["message"]
    assert "secret-must-never-escape" not in created.text
    assert client.get(f"{_BASE}/channels", headers=_HEADERS).get_json() == {"channels": []}

    blank_secret = client.post(
        f"{_BASE}/channels",
        headers=_HEADERS,
        json={"credentials": {**_CREDENTIALS, "verification_token": "   ", "encrypt_key": "valid-key"}},
    )
    assert blank_secret.status_code == 400
    assert "secret-must-never-escape" not in blank_secret.text

    tested = client.post(f"{_BASE}/channels:test", headers=_HEADERS, json=candidate)
    assert tested.status_code == 200
    assert tested.get_json()["status"] == "invalid_credentials"
    assert "Verification Token or Encrypt Key" in tested.get_json()["status_description"]
    assert "secret-must-never-escape" not in tested.text

    current = _create(client)
    address = f"{_BASE}/channels/{current['id']}"
    version = {"expected_config_version": current["config_version"]}
    clear_token = {**_UNCHANGED, "verification_token": None}
    edit = {**version, "credentials": clear_token}
    updated = client.patch(address, headers=_HEADERS, json=edit)
    assert updated.status_code == 400
    assert updated.get_json()["code"] == "bad_request"
    assert "Verification Token or Encrypt Key" in updated.get_json()["message"]
    replaced = client.post(f"{address}:replace", headers=_HEADERS, json={**version, **candidate})
    assert replaced.status_code == 400
    assert replaced.get_json()["code"] == "bad_request"
    assert "Verification Token or Encrypt Key" in replaced.get_json()["message"]

    tested_saved = client.post(f"{address}:test", headers=_HEADERS, json=edit)
    assert tested_saved.status_code == 200
    assert tested_saved.get_json() == tested.get_json()
    assert client.get(address, headers=_HEADERS).get_json()["summary"] == current
    assert dispatched == []


def test_stream_mode_allows_feishu_without_webhook_authentication(
    api_context: _ApiContext,
    deployment_cipher: BoundCredentialCipher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, sessions, _ = api_context
    stream_service = DeploymentIMChannelService(sessions, deployment_cipher, IMEventTransportMode.STREAM)
    monkeypatch.setattr(im_channel, "build_deployment_im_channel_service", lambda: stream_service)
    no_auth: dict[str, object] = {**_CREDENTIALS, "verification_token": None, "encrypt_key": None}

    tested = client.post(f"{_BASE}/channels:test", headers=_HEADERS, json={"credentials": no_auth})
    assert tested.status_code == 200
    assert tested.get_json()["status"] == "connected"

    created = client.post(f"{_BASE}/channels", headers=_HEADERS, json={"credentials": no_auth})
    assert created.status_code == 200
    assert created.get_json()["summary"]["webhook_url"] is None


def test_channel_http_lifecycle_and_cas(api_context: _ApiContext) -> None:
    client, sessions, dispatched = api_context
    assert len(client.get(f"{_BASE}/channel-providers", headers=_HEADERS).get_json()["im_providers"]) == 6
    assert client.get(f"{_BASE}/channels", headers=_HEADERS).get_json() == {"channels": []}
    created = _create(client)
    channel_id = created["id"]
    detail = client.get(f"{_BASE}/channels/{channel_id}", headers=_HEADERS)
    assert detail.status_code == 200
    assert detail.get_json()["credentials"]["app_secret"] == {"type": "redacted"}
    assert "secret-must-never-escape" not in detail.text
    with sessions() as session:
        row = session.scalar(select(HumanInputIMChannel))
        assert row is not None
        assert "secret-must-never-escape" not in str(row.encrypted_credentials)
        assert row.configured_by_account_id is None
    duplicate = client.post(f"{_BASE}/channels", headers=_HEADERS, json={"credentials": _CREDENTIALS})
    assert duplicate.status_code == 409
    assert duplicate.get_json()["code"] == "conflict"
    edit = {"credentials": _UNCHANGED, "expected_config_version": created["config_version"]}
    tested = client.post(f"{_BASE}/channels/{channel_id}:test", headers=_HEADERS, json=edit)
    assert tested.status_code == 200
    assert tested.get_json()["status"] == "connected"
    assert client.get(f"{_BASE}/channels/{channel_id}", headers=_HEADERS).get_json()["summary"] == created
    updated = client.patch(f"{_BASE}/channels/{channel_id}", headers=_HEADERS, json=edit)
    assert updated.status_code == 200
    assert updated.get_json()["summary"]["id"] == channel_id
    assert updated.get_json()["summary"]["config_version"] != created["config_version"]
    stale = client.patch(f"{_BASE}/channels/{channel_id}", headers=_HEADERS, json=edit)
    assert stale.status_code == 409
    assert stale.get_json()["code"] == "provider_configuration_updated"
    stale_test = client.post(f"{_BASE}/channels/{channel_id}:test", headers=_HEADERS, json=edit)
    assert stale_test.status_code == 409
    assert stale_test.get_json()["code"] == "provider_configuration_updated"
    stale_replacement = client.post(
        f"{_BASE}/channels/{channel_id}:replace",
        headers=_HEADERS,
        json={"credentials": _CREDENTIALS, "expected_config_version": created["config_version"]},
    )
    assert stale_replacement.status_code == 409
    assert stale_replacement.get_json()["code"] == "provider_configuration_updated"
    stale_delete = client.delete(
        f"{_BASE}/channels/{channel_id}",
        headers=_HEADERS,
        query_string={"expected_config_version": created["config_version"]},
    )
    assert stale_delete.status_code == 409
    assert stale_delete.get_json()["code"] == "provider_configuration_updated"
    replacement = client.post(
        f"{_BASE}/channels/{channel_id}:replace",
        headers=_HEADERS,
        json={
            "credentials": _CREDENTIALS,
            "expected_config_version": updated.get_json()["summary"]["config_version"],
        },
    )
    assert replacement.status_code == 200
    assert replacement.get_json()["summary"]["id"] != channel_id
    assert client.get(f"{_BASE}/channels/{channel_id}", headers=_HEADERS).status_code == 404
    summary = replacement.get_json()["summary"]
    deleted = client.delete(
        f"{_BASE}/channels/{summary['id']}",
        headers=_HEADERS,
        query_string={"expected_config_version": summary["config_version"]},
    )
    assert deleted.status_code == 200
    assert deleted.get_json() == {"channel_id": summary["id"]}
    assert dispatched == []


def test_sync_reuses_original_ee_initiator_and_latest_results(api_context: _ApiContext) -> None:
    client, _, dispatched = api_context
    assert (
        client.get(f"{_BASE}/sync-runs/latest", headers=_HEADERS).get_json()["code"] == "im_integration_not_configured"
    )
    _create(client)
    assert client.get(f"{_BASE}/sync-runs/latest", headers=_HEADERS).get_json()["code"] == "im_sync_run_not_found"
    first = client.post(
        f"{_BASE}/sync-runs",
        headers=_HEADERS,
        json={
            "started_by_sys_user_id": "00000000-0000-0000-0000-000000000001",
        },
    )
    assert first.status_code == 200, first.get_json()
    second = client.post(
        f"{_BASE}/sync-runs",
        headers=_HEADERS,
        json={
            "started_by_sys_user_id": "00000000-0000-0000-0000-000000000002",
        },
    )
    assert second.get_json() == first.get_json()
    assert second.get_json()["run"]["started_by_sys_user_id"] == "00000000-0000-0000-0000-000000000001"
    assert second.get_json()["run"]["initiator_display_name"] == ""
    assert len(dispatched) == 2
    latest = client.get(f"{_BASE}/sync-runs/latest", headers=_HEADERS)
    assert latest.get_json() == first.get_json()
    page = client.get(f"{_BASE}/sync-runs/latest/records?result=added", headers=_HEADERS)
    assert page.status_code == 200
    assert page.get_json() == {"data": [], "page": 1, "limit": 20, "total": 0}
    assert client.get(f"{_BASE}/sync-runs/latest/records?result=all", headers=_HEADERS).status_code == 400


def _seed_contact(
    sessions: sessionmaker[Session], email: str, *, status: AccountStatus = AccountStatus.ACTIVE
) -> ContactId:
    with sessions.begin() as session:
        account = Account(name=email.split("@")[0], email=email, status=status)
        account.created_at = datetime(2020, 1, 1)
        session.add(account)
        session.flush()
        contact_id = SQLAlchemyContactRepository(session).provision_account_backed_contact(AccountId(account.id))
    return contact_id


def test_organization_contacts_and_atomic_default_binding(api_context: _ApiContext) -> None:
    client, sessions, _ = api_context
    first = _seed_contact(sessions, "first@example.com")
    second = _seed_contact(sessions, "second@example.com")
    _seed_contact(sessions, "disabled@example.com", status=AccountStatus.BANNED)
    listed = client.get(f"{_BASE}/contacts", headers=_HEADERS)
    assert listed.status_code == 200
    assert listed.get_json()["total"] == 2
    assert listed.get_json()["data"][0]["joined_at"] == 1577836800
    assert "type" not in listed.get_json()["data"][0]
    assert client.get(f"{_BASE}/contacts?keyword=SECOND", headers=_HEADERS).get_json()["total"] == 1
    current_channel = _create(client)
    assert client.get(f"{_BASE}/identities", headers=_HEADERS).get_json()["total"] == 0
    run = client.post(
        f"{_BASE}/sync-runs",
        headers=_HEADERS,
        json={
            "started_by_sys_user_id": "00000000-0000-0000-0000-000000000001",
        },
    ).get_json()["run"]
    identity_id = IMIdentityId("00000000-0000-0000-0000-000000000099")
    with sessions.begin() as session:
        channel = DeploymentIMChannelReader(session).get()
        assert channel is not None
        SQLAlchemyIMIdentityRepository(session, channel.id).create(
            identity_id,
            IMIdentityObservation(
                "provider-user",
                "Provider Name",
                "first@example.com",
                OpaqueProviderPayload({}),
                IMSyncRunId(run["id"]),
                datetime(2026, 1, 1),
            ),
        )
    from core.human_input_v2.shared import TenantId
    from models.account import Tenant
    from models.human_input_v2 import HumanInputIMBindingWorkspaceOverride
    from repositories.human_input_v2.im_binding_repository import IMBindingAssignment
    from repositories.human_input_v2.sqlalchemy_im_binding_repository import SQLAlchemyIMBindingRepository

    with sessions.begin() as session:
        tenant = Tenant(name="Override workspace")
        session.add(tenant)
        session.flush()
        channel = DeploymentIMChannelReader(session).get()
        assert channel is not None
        override = SQLAlchemyIMBindingRepository(session, channel.id).set_workspace_override(
            TenantId(tenant.id),
            IMBindingAssignment(first, identity_id, datetime(2026, 1, 1)),
            bound_by_account_id=None,
        )
    bound = client.put(f"{_BASE}/contacts/{first}/bindings", headers=_HEADERS, json={"identity_id": identity_id})
    assert bound.status_code == 200, bound.get_json()
    binding_id = bound.get_json()["contact"]["im_bindings"][0]["id"]
    repeated = client.put(f"{_BASE}/contacts/{first}/bindings", headers=_HEADERS, json={"identity_id": identity_id})
    assert repeated.get_json() == bound.get_json()
    detail = client.get(f"{_BASE}/contacts/{first}", headers=_HEADERS)
    assert detail.get_json()["im_binding_details"][0]["identity"]["provider_user_id"] == "provider-user"
    identities = client.get(f"{_BASE}/identities?keyword=Provider", headers=_HEADERS)
    assert identities.get_json()["data"][0]["binding_status"] == "bound"
    rejected = client.put(
        f"{_BASE}/contacts/{second}/bindings",
        headers=_HEADERS,
        json={
            "identity_id": "00000000-0000-0000-0000-000000000098",
        },
    )
    assert rejected.status_code == 404
    assert (
        client.get(f"{_BASE}/contacts/{first}", headers=_HEADERS).get_json()["contact"]["im_bindings"][0]["id"]
        == binding_id
    )
    moved = client.put(f"{_BASE}/contacts/{second}/bindings", headers=_HEADERS, json={"identity_id": identity_id})
    assert moved.status_code == 200
    new_id = moved.get_json()["contact"]["im_bindings"][0]["id"]
    assert new_id != binding_id
    assert client.get(f"{_BASE}/contacts/{first}", headers=_HEADERS).get_json()["contact"]["im_bindings"] == []
    deleted = client.delete(f"{_BASE}/contacts/{second}/bindings", headers=_HEADERS)
    assert deleted.status_code == 200
    assert deleted.get_json() == {"binding_id": new_id}
    assert (
        client.delete(f"{_BASE}/contacts/{second}/bindings", headers=_HEADERS).get_json()["code"]
        == "im_binding_not_found"
    )
    with sessions() as session:
        assert len(session.scalars(select(HumanInputContactIdentity)).all()) == 3
        preserved = session.get(HumanInputIMBindingWorkspaceOverride, str(override.id))
        assert preserved is not None
        assert preserved.im_identity_id == str(identity_id)
    client.put(f"{_BASE}/contacts/{first}/bindings", headers=_HEADERS, json={"identity_id": identity_id})
    replacement = client.post(
        f"{_BASE}/channels/{current_channel['id']}:replace",
        headers=_HEADERS,
        json={
            "credentials": _CREDENTIALS,
            "expected_config_version": current_channel["config_version"],
        },
    )
    assert replacement.status_code == 200
    assert client.get(f"{_BASE}/identities", headers=_HEADERS).get_json()["total"] == 0
    assert client.get(f"{_BASE}/contacts/{first}", headers=_HEADERS).get_json()["contact"]["im_bindings"] == []


def test_authentication_and_sanitized_boundary_errors(
    api_context: _ApiContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, _ = api_context
    assert client.get(f"{_BASE}/channels").status_code == 401
    assert client.get(f"{_BASE}/channels", headers={"X-Inner-Api-Key": "wrong"}).status_code == 401
    monkeypatch.setattr(dify_config, "INNER_API", False)
    assert client.get(f"{_BASE}/channels", headers=_HEADERS).status_code == 404
    monkeypatch.setattr(dify_config, "INNER_API", True)
    response = client.post(
        f"{_BASE}/channels",
        headers=_HEADERS,
        json={
            "credentials": {"provider": "slack", "bot_token": "secret-must-never-escape"},
            "tenant_id": "spoofed-owner",
        },
    )
    assert response.status_code == 400
    assert "secret-must-never-escape" not in response.text
    assert client.get(f"{_BASE}/contacts?tenant_id=spoofed", headers=_HEADERS).status_code == 400


def test_generated_schema_documents_both_collection_operations(inner_app: Flask) -> None:
    with inner_app.test_request_context():
        schema = api.__schema__
    assert isinstance(schema, dict)
    paths = schema["paths"]
    assert isinstance(paths, dict)
    operations = {
        (path, method)
        for path, methods in paths.items()
        if path.startswith("/enterprise/human-input/v2") and isinstance(methods, dict)
        for method in methods
        if method in {"get", "post", "patch", "delete", "put"}
    }
    assert ("/enterprise/human-input/v2/channels", "get") in operations
    assert ("/enterprise/human-input/v2/channels", "post") in operations
    assert ("/enterprise/human-input/v2/contacts:batch-get-by-account-ids", "post") in operations
    assert len(operations) == 18


def test_persistence_failure_uses_global_error_response(api_context: _ApiContext) -> None:
    client, sessions, _ = api_context

    def fail_write(_session: Session, _context: object, _instances: object) -> Never:
        raise StatementError(
            "raw database error",
            "INSERT ciphertext",
            {"ciphertext": "private-ciphertext-parameter"},
            ConnectionError(),
        )

    event.listen(sessions, "before_flush", fail_write)
    try:
        response = client.post(f"{_BASE}/channels", headers=_HEADERS, json={"credentials": _CREDENTIALS})
    finally:
        event.remove(sessions, "before_flush", fail_write)
    assert response.status_code == 500
    assert response.get_json()["code"] == "unknown"
    assert "private-ciphertext-parameter" not in response.text
    assert "secret-must-never-escape" not in response.text


@pytest.mark.parametrize("operation", ["get_detail", "update", "delete", "replace", "test_saved"])
def test_addressed_channel_operations_preserve_not_found_contract(api_context: _ApiContext, operation: str) -> None:
    from controllers.common.human_input_v2.config_version import encode_im_config_version
    from repositories.human_input_v2.im_channel_repository import IMChannelId

    client, _, _ = api_context
    channel_id = "00000000-0000-0000-0000-000000000001"
    version = encode_im_config_version(IMChannelId(channel_id), 1)
    path = f"{_BASE}/channels/{channel_id}"
    if operation == "get_detail":
        response = client.get(path, headers=_HEADERS)
    elif operation == "delete":
        response = client.delete(path, headers=_HEADERS, query_string={"expected_config_version": version})
    elif operation == "update":
        response = client.patch(
            path, headers=_HEADERS, json={"credentials": _UNCHANGED, "expected_config_version": version}
        )
    elif operation == "replace":
        response = client.post(
            f"{path}:replace", headers=_HEADERS, json={"credentials": _CREDENTIALS, "expected_config_version": version}
        )
    else:
        response = client.post(
            f"{path}:test", headers=_HEADERS, json={"credentials": _UNCHANGED, "expected_config_version": version}
        )
    assert response.status_code == 404
    assert response.get_json()["code"] == "not_found"


@pytest.mark.parametrize("operation", ["put", "delete"])
def test_binding_operations_preserve_missing_contact_contract(api_context: _ApiContext, operation: str) -> None:
    client, _, _ = api_context
    _create(client)
    path = f"{_BASE}/contacts/00000000-0000-0000-0000-000000000001/bindings"
    if operation == "put":
        response = client.put(path, headers=_HEADERS, json={"identity_id": "00000000-0000-0000-0000-000000000002"})
    else:
        response = client.delete(path, headers=_HEADERS)
    assert response.status_code == 404
    assert response.get_json()["code"] == "contact_not_found"


@pytest.mark.parametrize("path", ["/sync-runs/latest", "/sync-runs/latest/records?result=added"])
def test_latest_sync_operations_preserve_run_not_found_contract(api_context: _ApiContext, path: str) -> None:
    client, _, _ = api_context
    _create(client)
    response = client.get(f"{_BASE}{path}", headers=_HEADERS)
    assert response.status_code == 404
    assert response.get_json()["code"] == "im_sync_run_not_found"


def test_uninitialized_deployment_key_rejects_save_before_provider_io(
    api_context: _ApiContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sessions, _ = api_context

    class UnavailableCipher:
        def encrypt(self, *_args: object, **_kwargs: object) -> Never:
            raise CredentialKeyUnavailableError("Unavailable deployment key")

        decrypt = encrypt

    def unexpected_provider(_credentials: object) -> Never:
        pytest.fail("A failed encryption must prevent provider access")

    service = DeploymentIMChannelService(sessions, UnavailableCipher(), IMEventTransportMode.WEBHOOK)
    monkeypatch.setattr(im_channel, "build_deployment_im_channel_service", lambda: service)
    monkeypatch.setattr(channel_service, "build_im_provider_adapter", unexpected_provider)
    missing_auth = client.post(
        f"{_BASE}/channels",
        headers=_HEADERS,
        json={"credentials": {**_CREDENTIALS, "verification_token": None, "encrypt_key": None}},
    )
    assert missing_auth.status_code == 400
    assert missing_auth.get_json()["code"] == "bad_request"
    assert "Verification Token or Encrypt Key" in missing_auth.get_json()["message"]
    saved = client.post(f"{_BASE}/channels", headers=_HEADERS, json={"credentials": _CREDENTIALS})
    assert saved.status_code == 503


def test_expected_provider_failures_are_status_results_only_for_tests(
    api_context: _ApiContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, dispatched = api_context
    failure = CredentialTestFailure(
        CredentialTestFailureKind.AUTHENTICATION_REJECTED,
        "raw-provider-body-secret",
    )
    monkeypatch.setattr(FeishuIMProviderAdapter, "test_credentials", lambda _: failure)
    tested = client.post(f"{_BASE}/channels:test", headers=_HEADERS, json={"credentials": _CREDENTIALS})
    assert tested.status_code == 200
    assert tested.get_json()["status"] == "invalid_credentials"
    saved = client.post(f"{_BASE}/channels", headers=_HEADERS, json={"credentials": _CREDENTIALS})
    assert saved.status_code == 400
    assert "secret" not in tested.text + saved.text
    assert client.get(f"{_BASE}/channels", headers=_HEADERS).get_json() == {"channels": []}
    assert dispatched == []


@pytest.mark.parametrize(
    ("method", "suffix", "expected_status", "expected_code"),
    [
        ("PATCH", "", 409, "replacement_required"),
        ("POST", ":test", 400, "bad_request"),
    ],
)
def test_saved_channel_edits_require_the_existing_provider(
    api_context: _ApiContext, method: str, suffix: str, expected_status: int, expected_code: str
) -> None:
    client, _, _ = api_context
    created = _create(client)
    path = f"{_BASE}/channels/{created['id']}"
    response = client.open(
        f"{path}{suffix}",
        method=method,
        headers=_HEADERS,
        json={"credentials": {**_UNCHANGED, "provider": "lark"}, "expected_config_version": created["config_version"]},
    )

    assert response.status_code == expected_status
    assert response.get_json()["code"] == expected_code
    assert client.get(path, headers=_HEADERS).get_json()["summary"] == created


@pytest.mark.parametrize(("method", "suffix"), [("GET", ""), ("PATCH", ""), ("POST", ":replace"), ("POST", ":test")])
def test_saved_channel_operations_sanitize_unavailable_deployment_keys(
    api_context: _ApiContext, monkeypatch: pytest.MonkeyPatch, method: str, suffix: str
) -> None:
    client, _, _ = api_context
    created = _create(client)
    path = f"{_BASE}/channels/{created['id']}"
    payload = {
        "credentials": _CREDENTIALS if suffix == ":replace" else _UNCHANGED,
        "expected_config_version": created["config_version"],
    }

    def unavailable_key() -> Never:
        raise CredentialKeyUnavailableError("private-key-reference")

    with monkeypatch.context() as unavailable:
        unavailable.setattr(im_channel, "build_deployment_im_channel_service", unavailable_key)
        response = client.open(
            f"{path}{suffix}", method=method, headers=_HEADERS, json=None if method == "GET" else payload
        )

    assert response.status_code == 503
    assert response.get_json()["code"] == "credential_unavailable"
    assert "private-key-reference" not in response.text
    assert client.get(path, headers=_HEADERS).get_json()["summary"] == created


@pytest.mark.parametrize(("method", "suffix"), [("PATCH", ""), ("POST", ":replace"), ("POST", ":test")])
def test_saved_channel_provider_rejection_does_not_modify_configuration(
    api_context: _ApiContext, monkeypatch: pytest.MonkeyPatch, method: str, suffix: str
) -> None:
    client, _, dispatched = api_context
    created = _create(client)
    path = f"{_BASE}/channels/{created['id']}"
    failure = CredentialTestFailure(CredentialTestFailureKind.AUTHENTICATION_REJECTED, "private-provider-diagnostic")
    monkeypatch.setattr(FeishuIMProviderAdapter, "test_credentials", lambda _: failure)

    response = client.open(
        f"{path}{suffix}",
        method=method,
        headers=_HEADERS,
        json={
            "credentials": _CREDENTIALS if suffix == ":replace" else _UNCHANGED,
            "expected_config_version": created["config_version"],
        },
    )

    if suffix == ":test":
        assert response.status_code == 200
        assert response.get_json()["status"] == "invalid_credentials"
    else:
        assert response.status_code == 400
        assert response.get_json()["code"] == "bad_request"
    assert "private-provider-diagnostic" not in response.text
    assert client.get(path, headers=_HEADERS).get_json()["summary"] == created
    assert dispatched == []


def test_sync_rejects_a_stale_channel_without_queueing_a_run(
    api_context: _ApiContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sessions, dispatched = api_context
    created = _create(client)
    with sessions() as session:
        stale_channel = DeploymentIMChannelReader(session).get()
    assert stale_channel is not None
    updated = client.patch(
        f"{_BASE}/channels/{created['id']}",
        headers=_HEADERS,
        json={"credentials": _UNCHANGED, "expected_config_version": created["config_version"]},
    )
    assert updated.status_code == 200
    assert updated.get_json()["summary"]["config_version"] != created["config_version"]

    def unexpected_dispatch(_run_id: IMSyncRunId, _scope: DirectoryScope) -> Never:
        pytest.fail("A stale Channel revision cannot dispatch a sync")

    sync = IMSyncService(
        sessions,
        lambda _session, _scope: stale_channel,
        unexpected_dispatch,
        account_query=SQLAlchemyAccountRepository(sessions),
    )
    with monkeypatch.context() as stale:
        stale.setattr(im_sync, "build_im_sync_service", lambda: sync)
        response = client.post(
            f"{_BASE}/sync-runs",
            headers=_HEADERS,
            json={"started_by_sys_user_id": "00000000-0000-0000-0000-000000000001"},
        )

    assert response.status_code == 409
    assert response.get_json()["code"] == "im_sync_revision_changed"
    assert client.get(f"{_BASE}/sync-runs/latest", headers=_HEADERS).get_json()["code"] == "im_sync_run_not_found"
    assert dispatched == []


def test_dispatch_failure_preserves_queued_run_for_latest(
    api_context: _ApiContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sessions, _ = api_context
    _create(client)

    def unavailable(_run_id: IMSyncRunId, _scope: DirectoryScope) -> Never:
        raise ConnectionError("broker unavailable")

    sync = IMSyncService(
        sessions,
        lambda session, _: DeploymentIMChannelReader(session).get(),
        unavailable,
        account_query=SQLAlchemyAccountRepository(sessions),
    )
    monkeypatch.setattr(im_sync, "build_im_sync_service", lambda: sync)
    response = client.post(
        f"{_BASE}/sync-runs",
        headers=_HEADERS,
        json={
            "started_by_sys_user_id": "00000000-0000-0000-0000-000000000001",
        },
    )
    assert response.status_code == 503
    assert response.get_json()["code"] == "im_sync_dispatch_unavailable"
    latest = client.get(f"{_BASE}/sync-runs/latest", headers=_HEADERS)
    assert latest.status_code == 200
    assert latest.get_json()["run"]["status"] == "queued"


def test_deployment_worker_uses_global_contacts_without_initialization(
    api_context: _ApiContext, deployment_cipher: BoundCredentialCipher, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.human_input_v2.im_integration.adapters.entities import Directory, DirectoryEntry, ProviderUserId
    from core.human_input_v2.shared import DeploymentScope
    from models.human_input_v2 import HumanInputIMBinding
    from services.human_input_v2.im_channel_runtime import DifyIMChannelAdapterFactory
    from services.human_input_v2.im_contact_sync.composition import build_im_contact_sync_worker

    client, sessions, _ = api_context
    contact_id = _seed_contact(sessions, "first@example.com")
    # A read/sync must never allocate a Contact for an unprojected Account.
    with sessions.begin() as session:
        session.add(Account(name="Unprojected", email="unprojected@example.com", status=AccountStatus.ACTIVE))
    _create(client)
    run = client.post(
        f"{_BASE}/sync-runs",
        headers=_HEADERS,
        json={
            "started_by_sys_user_id": "00000000-0000-0000-0000-000000000001",
        },
    ).get_json()["run"]
    directory = Directory(
        (
            DirectoryEntry(ProviderUserId("provider-first"), "First", "first@example.com"),
            DirectoryEntry(ProviderUserId("provider-unprojected"), "Unprojected", "unprojected@example.com"),
        )
    )
    monkeypatch.setattr(_FeishuLarkDirectory, "read_directory", lambda _: directory)
    worker = build_im_contact_sync_worker(
        session_maker=sessions, deployment_adapter_factory=DifyIMChannelAdapterFactory(deployment_cipher)
    )
    finished = worker.execute(IMSyncRunId(run["id"]), DeploymentScope())
    assert finished.status.value == "succeeded"
    assert finished.added_count == 1
    assert finished.not_matched_count == 1
    with sessions() as session:
        assert len(session.scalars(select(HumanInputContactIdentity)).all()) == 1
        binding = session.scalar(select(HumanInputIMBinding))
        assert binding is not None
        assert binding.contact_id == str(contact_id)
    results = client.get(f"{_BASE}/sync-runs/latest/records?result=added", headers=_HEADERS)
    assert results.status_code == 200
    assert results.get_json()["data"][0]["result"]["contact"]["email"] == "first@example.com"
