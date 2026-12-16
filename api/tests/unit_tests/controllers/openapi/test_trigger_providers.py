import uuid
from collections.abc import Callable
from http import HTTPStatus
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest

from constants.oauth_bearer import TokenType
from controllers.common.fields import SimpleResultResponse
from controllers.openapi import trigger_providers
from controllers.openapi._errors import (
    CredentialOAuthOnly,
    ProviderNotFound,
    TriggerSubscriptionConflict,
    TriggerSubscriptionLimitExceeded,
    TriggerSubscriptionNotFound,
    TriggerSubscriptionProviderFailed,
)
from controllers.openapi._models import (
    PageQuery,
    TriggerSubscriptionCreatePayload,
    TriggerSubscriptionUpdatePayload,
)
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.subjects import AccountSubject
from controllers.openapi.trigger_providers import (
    TriggerProviderApi,
    TriggerProvidersApi,
    TriggerProviderSubscriptionApi,
    TriggerProviderSubscriptionsApi,
    _subscription_errors,
)
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.entities.common_entities import I18nObject
from libs.oauth_bearer import AuthContext
from services.trigger.api_entities import (
    SubscriptionBuilderApiEntity,
    TriggerProviderApiEntity,
    TriggerProviderSubscriptionApiEntity,
)
from services.trigger.builder_entities import TriggerCreationMethod
from services.trigger.subscription_service import (
    TriggerSubscriptionChangedError,
    TriggerSubscriptionInvalidError,
    TriggerSubscriptionLimitError,
    TriggerSubscriptionNameConflictError,
    TriggerSubscriptionNotFoundError,
    TriggerSubscriptionProviderError,
)
from tests.helpers.unit.model_factories import make_account, make_tenant

_PROVIDER = "langgenius/lark_trigger/lark_trigger"


def _ctx() -> Context:
    subject = AccountSubject(
        AuthContext(
            subject_email="caller@example.com",
            subject_issuer="dify:account",
            account_id=uuid.uuid4(),
            client_id="difyctl",
            token_id=uuid.uuid4(),
            token_type=TokenType.OAUTH_ACCOUNT,
            expires_at=None,
        )
    )
    ctx = Context(subject, MagicMock(spec=Session), {"workspace_id": "ws"})
    ctx._workspace = make_tenant(tenant_id="ws")
    ctx._caller = make_account(interface_language="en-US")
    return ctx


def _handler(view: Callable[..., object]) -> Callable[..., object]:
    handler = vars(view).get("__handler__")
    assert callable(handler)
    return handler


def _sub_entity(
    sub_id: str = "sub-1",
    name: str = "CE Release Bot",
    credential_type: CredentialType = CredentialType.UNAUTHORIZED,
) -> TriggerProviderSubscriptionApiEntity:
    return TriggerProviderSubscriptionApiEntity(
        id=sub_id,
        name=name,
        provider=_PROVIDER,
        credential_type=credential_type,
        credentials={},
        endpoint=f"https://example.com/triggers/plugin/{sub_id}",
        parameters={},
        properties={"lark_app_id": "cli_xxx", "lark_app_secret": "******"},
        workflows_in_use=1,
    )


def _provider_entity() -> TriggerProviderApiEntity:
    return TriggerProviderApiEntity(
        author="langgenius",
        name=_PROVIDER,
        label=I18nObject(en_US="Lark Triggers"),
        description=I18nObject(en_US="Lark trigger provider"),
        plugin_id="langgenius/lark_trigger",
        plugin_unique_identifier="langgenius/lark_trigger:0.1.2@abc",
        supported_creation_methods=[TriggerCreationMethod.MANUAL],
        subscription_constructor=None,
        subscription_schema=[],
        events=[],
    )


def _mock_triggers(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    triggers = SimpleNamespace(
        providers=SimpleNamespace(list=MagicMock(), get=MagicMock()),
        subscriptions=SimpleNamespace(list=MagicMock()),
        builders=SimpleNamespace(
            create_trigger_subscription_builder=MagicMock(),
            update_and_verify_builder=MagicMock(),
            update_and_build_builder=MagicMock(),
        ),
        subscription_management=SimpleNamespace(update=MagicMock(), delete=MagicMock()),
    )
    monkeypatch.setattr(trigger_providers, "application_services", lambda: SimpleNamespace(triggers=triggers))
    return triggers


def test_list_and_describe_trigger_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    triggers = _mock_triggers(monkeypatch)
    provider = _provider_entity()
    sub = _sub_entity()
    triggers.providers.list.return_value = [provider]
    triggers.providers.get.return_value = provider
    triggers.subscriptions.list.return_value = [sub]

    ctx = _ctx()
    listed = _handler(TriggerProvidersApi.get)(TriggerProvidersApi(), ctx, ctx.workspace.id, query=PageQuery())
    assert len(listed.data) == 1
    assert listed.data[0].provider == _PROVIDER
    assert listed.data[0].label == "Lark Triggers"

    detail = _handler(TriggerProviderApi.get)(TriggerProviderApi(), ctx, ctx.workspace.id, _PROVIDER)
    assert detail.provider == _PROVIDER
    assert len(detail.subscriptions) == 1
    assert detail.subscriptions[0].id == "sub-1"
    assert detail.subscriptions[0].endpoint == sub.endpoint


def test_create_manual_trigger_subscription(monkeypatch: pytest.MonkeyPatch) -> None:
    triggers = _mock_triggers(monkeypatch)
    sub = _sub_entity(sub_id="sub-new", name="Lark Bot")
    triggers.builders.create_trigger_subscription_builder.return_value = SubscriptionBuilderApiEntity(
        id="sub-new",
        name="",
        provider=_PROVIDER,
        endpoint=sub.endpoint,
        parameters={},
        properties={},
        credentials={},
        credential_type=CredentialType.UNAUTHORIZED,
    )
    triggers.subscriptions.list.return_value = [sub]

    ctx = _ctx()
    payload = TriggerSubscriptionCreatePayload(
        name="Lark Bot",
        credential_type="unauthorized",
        properties={"lark_app_id": "cli_xxx", "lark_app_secret": "sec", "lark_verification_token": "tok"},
    )
    row, status = _handler(TriggerProviderSubscriptionsApi.post)(
        TriggerProviderSubscriptionsApi(), ctx, ctx.workspace.id, _PROVIDER, body=payload
    )

    assert status == HTTPStatus.CREATED
    assert row.id == "sub-new"
    assert row.name == "Lark Bot"
    triggers.builders.update_and_verify_builder.assert_not_called()
    triggers.builders.update_and_build_builder.assert_called_once()


def test_create_api_key_subscription_verifies_before_build(monkeypatch: pytest.MonkeyPatch) -> None:
    triggers = _mock_triggers(monkeypatch)
    sub = _sub_entity(sub_id="sub-ak", name="GitHub", credential_type=CredentialType.API_KEY)
    triggers.builders.create_trigger_subscription_builder.return_value = SubscriptionBuilderApiEntity(
        id="sub-ak",
        name="",
        provider=_PROVIDER,
        endpoint=sub.endpoint,
        parameters={},
        properties={},
        credentials={},
        credential_type=CredentialType.API_KEY,
    )
    triggers.subscriptions.list.return_value = [sub]

    ctx = _ctx()
    payload = TriggerSubscriptionCreatePayload(
        name="GitHub",
        credential_type="api-key",
        credentials={"api_key": "secret-key"},
        parameters={"repo": "langgenius/dify"},
    )
    row, status = _handler(TriggerProviderSubscriptionsApi.post)(
        TriggerProviderSubscriptionsApi(), ctx, ctx.workspace.id, _PROVIDER, body=payload
    )

    assert status == HTTPStatus.CREATED
    assert row.id == "sub-ak"
    triggers.builders.update_and_verify_builder.assert_called_once()
    triggers.builders.update_and_build_builder.assert_called_once()


def test_create_oauth2_subscription_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_triggers(monkeypatch)
    ctx = _ctx()
    payload = TriggerSubscriptionCreatePayload(name="OAuth", credential_type="oauth2")
    with pytest.raises(CredentialOAuthOnly):
        _handler(TriggerProviderSubscriptionsApi.post)(
            TriggerProviderSubscriptionsApi(), ctx, ctx.workspace.id, _PROVIDER, body=payload
        )


def test_get_update_delete_subscription(monkeypatch: pytest.MonkeyPatch) -> None:
    triggers = _mock_triggers(monkeypatch)
    sub = _sub_entity(sub_id="sub-1", name="Original")
    updated_sub = _sub_entity(sub_id="sub-1", name="Renamed")
    triggers.subscriptions.list.side_effect = [[sub], [sub], [updated_sub], [updated_sub]]

    ctx = _ctx()
    fetched = _handler(TriggerProviderSubscriptionApi.get)(
        TriggerProviderSubscriptionApi(), ctx, ctx.workspace.id, _PROVIDER, "sub-1"
    )
    assert fetched.name == "Original"

    patched = _handler(TriggerProviderSubscriptionApi.patch)(
        TriggerProviderSubscriptionApi(),
        ctx,
        ctx.workspace.id,
        _PROVIDER,
        "sub-1",
        body=TriggerSubscriptionUpdatePayload(name="Renamed", properties={"lark_verification_token": "new"}),
    )
    assert patched.name == "Renamed"
    triggers.subscription_management.update.assert_called_once()

    deleted = _handler(TriggerProviderSubscriptionApi.delete)(
        TriggerProviderSubscriptionApi(), ctx, ctx.workspace.id, _PROVIDER, "sub-1"
    )
    assert deleted == SimpleResultResponse(result="success")
    triggers.subscription_management.delete.assert_called_once_with(
        tenant_id=ctx.workspace.id,
        subscription_id="sub-1",
    )


def test_missing_subscription_raises_404(monkeypatch: pytest.MonkeyPatch) -> None:
    triggers = _mock_triggers(monkeypatch)
    triggers.subscriptions.list.return_value = []
    ctx = _ctx()
    with pytest.raises(TriggerSubscriptionNotFound):
        _handler(TriggerProviderSubscriptionApi.get)(
            TriggerProviderSubscriptionApi(), ctx, ctx.workspace.id, _PROVIDER, "missing"
        )


def test_invalid_provider_raises_404(monkeypatch: pytest.MonkeyPatch) -> None:
    triggers = _mock_triggers(monkeypatch)
    triggers.subscriptions.list.side_effect = ValueError("Trigger provider not found")
    ctx = _ctx()
    with pytest.raises(ProviderNotFound):
        _handler(TriggerProviderSubscriptionsApi.get)(
            TriggerProviderSubscriptionsApi(), ctx, ctx.workspace.id, "missing/provider/id", query=PageQuery()
        )


def test_update_payload_requires_at_least_one_field() -> None:
    with pytest.raises(ValidationError):
        TriggerSubscriptionUpdatePayload()


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (TriggerSubscriptionNotFoundError("gone"), TriggerSubscriptionNotFound),
        (TriggerSubscriptionNameConflictError("dup"), TriggerSubscriptionConflict),
        (TriggerSubscriptionChangedError("stale"), TriggerSubscriptionConflict),
        (TriggerSubscriptionLimitError("max"), TriggerSubscriptionLimitExceeded),
        (TriggerSubscriptionInvalidError("bad"), BadRequest),
        (TriggerSubscriptionProviderError("upstream"), TriggerSubscriptionProviderFailed),
    ],
)
def test_subscription_error_mapping(exc: Exception, expected: type[Exception]) -> None:
    with pytest.raises(expected):
        with _subscription_errors():
            raise exc
