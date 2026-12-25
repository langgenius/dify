"""HTTP contract for the EE Members page's Contact lookup."""

from collections.abc import Callable
from uuid import uuid4

import pytest
import sqlalchemy as sa
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

from controllers.inner_api import bp
from core.human_input_v2.entities import IMProvider
from models.account import Account, AccountStatus
from models.human_input_v2 import (
    ContactSubjectType,
    HumanInputContactIdentity,
    HumanInputIMBinding,
    HumanInputIMBindingWorkspaceOverride,
    HumanInputIMChannel,
)
from repositories.human_input_v2.channel_credentials import ChannelEncryptedCredentials

_URL = "/inner/api/enterprise/human-input/v2/contacts:batch-get-by-account-ids"
_HEADERS = {"X-Inner-Api-Key": "test-key"}


@pytest.fixture(scope="module")
def _inner_contact_app() -> Flask:
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app


@pytest.fixture
def client(_inner_contact_app: Flask, config_overrides: Callable[..., None]) -> FlaskClient:
    """Serve the registered Inner API against the test Session factory."""
    config_overrides(INNER_API=True, INNER_API_KEY="test-key")
    return _inner_contact_app.test_client()


def _identity(account_id: str) -> HumanInputContactIdentity:
    """Build an Account-backed identity with its own Contact ID."""
    identity = HumanInputContactIdentity(subject_type=ContactSubjectType.ACCOUNT, account_id=account_id)
    identity.id = str(uuid4())
    return identity


def _channel(owner_key: str, provider: IMProvider) -> HumanInputIMChannel:
    """Build a Channel whose credentials are irrelevant to the lookup."""
    channel = HumanInputIMChannel(
        owner_key=owner_key,
        provider=provider,
        provider_tenant_id="example-org",
        encrypted_credentials=ChannelEncryptedCredentials(ciphertext="opaque"),
        app_identifier="example-app",
        webhook_id=uuid4().hex,
    )
    channel.id = str(uuid4())
    return channel


def test_lookup_keeps_inactive_members_and_only_current_deployment_defaults(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    active = Account(name="Active", email="active@example.com")
    banned = Account(name="Banned", email="banned@example.com", status=AccountStatus.BANNED)
    bound = _identity(active.id)
    unbound = _identity(banned.id)
    tenant_id = str(uuid4())
    deployment = _channel("deployment", IMProvider.FEISHU)
    workspace = _channel(f"workspace:{tenant_id}", IMProvider.SLACK)
    default = HumanInputIMBinding(channel_id=deployment.id, contact_id=bound.id, im_identity_id=str(uuid4()))
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                active,
                banned,
                bound,
                unbound,
                deployment,
                workspace,
                default,
                HumanInputIMBinding(channel_id=workspace.id, contact_id=unbound.id, im_identity_id=str(uuid4())),
                HumanInputIMBinding(channel_id=str(uuid4()), contact_id=unbound.id, im_identity_id=str(uuid4())),
                HumanInputIMBindingWorkspaceOverride(
                    channel_id=deployment.id, tenant_id=tenant_id, contact_id=unbound.id, im_identity_id=str(uuid4())
                ),
            ]
        )

    response = client.post(_URL, json={"account_ids": [active.id, banned.id]}, headers=_HEADERS)

    assert response.status_code == 200
    assert response.json == {
        "im_contacts_by_account_id": {
            active.id: {"contact_id": bound.id, "im_bindings": [{"id": default.id, "provider": "feishu"}]},
            banned.id: {"contact_id": unbound.id, "im_bindings": []},
        }
    }


def test_lookup_without_a_channel_returns_the_existing_contact_once(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    account = Account(name="Member", email="member@example.com")
    identity = _identity(account.id)
    with sqlite_session_factory.begin() as session:
        session.add_all([account, identity])

    response = client.post(_URL, json={"account_ids": [account.id, account.id]}, headers=_HEADERS)

    assert response.status_code == 200
    assert response.json == {"im_contacts_by_account_id": {account.id: {"contact_id": identity.id, "im_bindings": []}}}


def test_empty_lookup_returns_an_empty_map(client: FlaskClient) -> None:
    response = client.post(_URL, json={"account_ids": []}, headers=_HEADERS)

    assert response.status_code == 200
    assert response.json == {"im_contacts_by_account_id": {}}


@pytest.mark.parametrize(
    ("account_exists", "status", "code"),
    [
        (False, 404, "account_not_found"),
        (True, 500, "account_contact_identity_missing"),
    ],
)
def test_missing_account_or_identity_fails_the_whole_batch(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    account_exists: bool,
    status: int,
    code: str,
) -> None:
    valid = Account(name="Member", email="member@example.com")
    missing = Account(name="Other member", email="other@example.com")
    with sqlite_session_factory.begin() as session:
        # An identity can outlive its Account, whose existence is authoritative.
        missing_record = missing if account_exists else _identity(missing.id)
        session.add_all([valid, _identity(valid.id), missing_record])

    response = client.post(_URL, json={"account_ids": [valid.id, missing.id]}, headers=_HEADERS)

    assert response.status_code == status
    body = response.json
    assert isinstance(body, dict)
    assert body["code"] == code
    assert "im_contacts_by_account_id" not in body
    with sqlite_session_factory() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(HumanInputContactIdentity)) == (
            1 if account_exists else 2
        )


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"account_ids": None},
        {"account_ids": ["invalid-uuid"]},
        {"account_ids": [str(uuid4())] * 101},
        {"account_ids": [], "tenant_id": str(uuid4())},
    ],
)
def test_invalid_lookup_payload(client: FlaskClient, payload: dict[str, object]) -> None:
    response = client.post(_URL, json=payload, headers=_HEADERS)

    assert response.status_code == 400
    assert response.get_json()["code"] == "invalid_param"


@pytest.mark.parametrize("headers", [{}, {"X-Inner-Api-Key": "wrong-key"}])
def test_lookup_requires_inner_api_authentication(client: FlaskClient, headers: dict[str, str]) -> None:
    response = client.post(_URL, json={"account_ids": []}, headers=headers)

    assert response.status_code == 401
    body = response.json
    assert isinstance(body, dict)
    assert body["code"] == "inner_api_unauthorized"


def test_lookup_is_unavailable_when_inner_api_is_disabled(
    client: FlaskClient, config_overrides: Callable[..., None]
) -> None:
    config_overrides(INNER_API=False)

    response = client.post(_URL, json={"account_ids": []}, headers=_HEADERS)

    assert response.status_code == 404
