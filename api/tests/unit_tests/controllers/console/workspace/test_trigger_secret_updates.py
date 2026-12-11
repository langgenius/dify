"""Trigger routes accept secret patches and report secrets as write-only state.

Requests run through the real Console admission, SQL and plugin HTTP transport; only the plugin
daemon is a local HTTP server, which records the credentials Dify sends it. Subscription updates
and builders hold Redis locks and drafts, so their cases live in the container tests.
"""

from contextvars import Context
from http import HTTPStatus

import pytest
from sqlalchemy import select

from core.entities.provider_entities import ProviderConfig, ProviderConfigType
from models.trigger import TriggerSubscription
from tests.unit_tests.controllers.console.workspace import test_trigger_oauth_client, test_trigger_subscription_builder
from tests.unit_tests.controllers.console.workspace.test_trigger_oauth_client import _PROVIDER, _Harness
from tests.unit_tests.controllers.console.workspace.test_trigger_provider_query import _provider
from tests.unit_tests.controllers.console.workspace.test_trigger_subscription_builder import _Daemon
from tests.unit_tests.controllers.console.workspace.test_trigger_subscription_query import _add_subscription

application_redis = test_trigger_oauth_client.application_redis
harness = test_trigger_oauth_client.harness
daemon = test_trigger_subscription_builder.daemon

_PROVIDERS = "/console/api/workspaces/current/trigger-provider"
_STORED = {"token": "stored-token-value", "region": "us"}
_CLEAR_REQUIRED: dict[str, object] = {"credentials": {"region": "eu"}, "secret_updates": {"token": None}}
_INVALID_UPDATE = "invalid_credential_secret_update"


def _schema_field(name: str, type_: ProviderConfigType, *, required: bool = False) -> dict[str, object]:
    return ProviderConfig(name=name, type=type_, required=required).model_dump(mode="json")


@pytest.fixture(autouse=True)
def _secret_provider(daemon: _Daemon) -> None:
    """Declare a required secret credential and a secret subscription property."""
    provider = _provider()
    declaration = provider["declaration"]
    assert isinstance(declaration, dict)
    declaration["subscription_constructor"] = {
        "parameters": list[object](),
        "credentials_schema": [
            _schema_field("token", ProviderConfigType.SECRET_INPUT, required=True),
            _schema_field("region", ProviderConfigType.TEXT_INPUT),
        ],
    }
    declaration["subscription_schema"] = [
        _schema_field("secret", ProviderConfigType.SECRET_INPUT),
        _schema_field("repository", ProviderConfigType.TEXT_INPUT),
    ]
    daemon.provider = provider


def _sent_credentials(daemon: _Daemon) -> list[object]:
    """Credentials of every request Dify dispatched to the plugin (as opposed to metadata reads)."""
    sent: list[object] = []
    for request in daemon.requests:
        data = request.payload.get("data")
        if request.method == "POST" and isinstance(data, dict):
            sent.append(data.get("credentials"))
    return sent


def _stored_credentials(harness: _Harness, subscription_id: str) -> dict[str, object]:
    with harness.session_factory() as session:
        subscription = session.scalar(select(TriggerSubscription).where(TriggerSubscription.id == subscription_id))
        assert subscription is not None
        return dict(subscription.credentials)


def test_subscription_list_reports_secret_state_without_values(harness: _Harness) -> None:
    _add_subscription(harness, credentials=_STORED, properties={"secret": "short", "repository": "dify"})

    response = Context().run(harness.call, "GET", url=f"{_PROVIDERS}/{_PROVIDER}/subscriptions/list")

    assert response.status_code == HTTPStatus.OK
    [row] = response.get_json()
    assert row["secrets"] == {"token": {"configured": True, "hint": "alue"}}
    assert row["property_secrets"] == {"secret": {"configured": True, "hint": None}}
    assert "stored-token-value" not in response.get_data(as_text=True)


def test_verify_merges_secret_updates_with_the_stored_credentials(harness: _Harness, daemon: _Daemon) -> None:
    subscription = _add_subscription(harness, credentials=_STORED)

    response = Context().run(
        harness.call,
        "POST",
        url=f"{_PROVIDERS}/{_PROVIDER}/subscriptions/verify/{subscription.id}",
        payload={"credentials": {"region": "eu"}, "secret_updates": {}},
    )

    assert response.status_code == HTTPStatus.OK
    assert response.get_json() == {"verified": True}
    assert _sent_credentials(daemon) == [{"token": "stored-token-value", "region": "eu"}]


def test_verify_rejects_clearing_a_required_secret(harness: _Harness, daemon: _Daemon) -> None:
    subscription = _add_subscription(harness, credentials=_STORED)

    response = Context().run(
        harness.call,
        "POST",
        url=f"{_PROVIDERS}/{_PROVIDER}/subscriptions/verify/{subscription.id}",
        payload=_CLEAR_REQUIRED,
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["code"] == _INVALID_UPDATE
    assert "token" in response.get_json()["message"]
    assert _sent_credentials(daemon) == []
    assert _stored_credentials(harness, subscription.id) == _STORED


_OPTIONS = "/console/api/workspaces/current/plugin/parameters/dynamic-options-with-credentials"
_OPTION_TARGET = {"plugin_id": "langgenius/github", "provider": "github", "action": "push", "parameter": "branch"}


def test_dynamic_options_merge_secret_updates_with_the_subscription(harness: _Harness, daemon: _Daemon) -> None:
    subscription = _add_subscription(harness, credentials=_STORED)
    daemon.response_data = {"options": [{"value": "main", "label": {"en_US": "main"}}]}

    response = Context().run(
        harness.call,
        "POST",
        url=_OPTIONS,
        payload={
            **_OPTION_TARGET,
            "credential_id": subscription.id,
            "credentials": {"region": "eu"},
            "secret_updates": {"token": "patched-token"},
        },
    )

    assert response.status_code == HTTPStatus.OK
    assert response.get_json()["options"][0]["value"] == "main"
    assert _sent_credentials(daemon) == [{"token": "patched-token", "region": "eu"}]
    assert _stored_credentials(harness, subscription.id) == _STORED


def test_dynamic_options_reject_clearing_a_required_secret(harness: _Harness, daemon: _Daemon) -> None:
    subscription = _add_subscription(harness, credentials=_STORED)

    response = Context().run(
        harness.call,
        "POST",
        url=_OPTIONS,
        payload={**_OPTION_TARGET, "credential_id": subscription.id, **_CLEAR_REQUIRED},
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["code"] == _INVALID_UPDATE
    assert _sent_credentials(daemon) == []
