"""A workflow app's triggers and webhook address: what each answers, and what a missing one says."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

import pytest
from werkzeug.exceptions import NotFound

from controllers.openapi import app_triggers
from controllers.openapi._errors import AppTriggerNotFound, WebhookNotFound
from controllers.openapi._models import AppTriggerListResponse, AppTriggerPatch, AppTriggerRow, AppWebhookResponse
from controllers.openapi.app_triggers import AppTriggerApi, AppTriggersApi, AppWebhookApi
from machinery.context import RequestContext
from services.app.console_service import ConsoleAppNotFoundError
from services.trigger.app_trigger_store import (
    AppTriggerNotFoundError,
    AppTriggerRecord,
    WebhookTriggerNotFoundError,
    WebhookTriggerRecord,
)
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_TRIGGER_ID = "11111111-1111-4111-8111-111111111111"
_NOW = datetime(2026, 12, 24)
_TRIGGER = AppTriggerRecord(_TRIGGER_ID, "trigger-schedule", "Every morning", "start", None, "enabled", _NOW, _NOW)


@dataclass
class _Triggers:
    error: Exception | None = None
    switched: list[tuple[str, bool]] = field(default_factory=list)

    def _admit(self, context: RequestContext, app_id: str) -> None:
        assert (context, app_id) == (_CONTEXT, "app-1")
        if self.error is not None:
            raise self.error

    def list_triggers(self, context: RequestContext, app_id: str) -> tuple[AppTriggerRecord, ...]:
        self._admit(context, app_id)
        return (_TRIGGER,)

    def set_enabled(self, context: RequestContext, app_id: str, trigger_id: str, *, enabled: bool) -> AppTriggerRecord:
        self._admit(context, app_id)
        self.switched.append((trigger_id, enabled))
        return replace(_TRIGGER, status="enabled" if enabled else "disabled")

    def get_webhook(self, context: RequestContext, app_id: str, node_id: str) -> WebhookTriggerRecord:
        self._admit(context, app_id)
        return WebhookTriggerRecord("row-1", "hook-1", node_id, _NOW)


@dataclass
class _Apps:
    triggers: _Triggers


@dataclass
class _Services:
    apps: _Apps


@pytest.fixture
def triggers(monkeypatch: pytest.MonkeyPatch) -> _Triggers:
    triggers = _Triggers()
    monkeypatch.setattr(app_triggers, "application_services", lambda: _Services(_Apps(triggers)))
    return triggers


def _call(view: Callable[..., object], api: object, **kwargs: object) -> object:
    return openapi_handler(view)(api, _CONTEXT, app_id="app-1", **kwargs)


def _list() -> object:
    return _call(AppTriggersApi.get, AppTriggersApi())


def _switch_off(trigger_id: str = _TRIGGER_ID) -> object:
    return _call(AppTriggerApi.patch, AppTriggerApi(), trigger_id=trigger_id, body=AppTriggerPatch(enabled=False))


def _webhook() -> object:
    return _call(AppWebhookApi.get, AppWebhookApi(), node_id="hook")


@pytest.mark.usefixtures("triggers")
def test_the_list_says_what_each_trigger_is_and_whether_it_is_on() -> None:
    response = _list()

    assert isinstance(response, AppTriggerListResponse)
    assert [(row.id, row.type, row.status) for row in response.data] == [(_TRIGGER_ID, "trigger-schedule", "enabled")]


def test_a_trigger_is_switched_off(triggers: _Triggers) -> None:
    response = _switch_off()

    assert isinstance(response, AppTriggerRow)
    assert response.status == "disabled"
    assert triggers.switched == [(_TRIGGER_ID, False)]


def test_an_id_that_is_no_uuid_is_an_unknown_trigger(triggers: _Triggers) -> None:
    with pytest.raises(AppTriggerNotFound):
        _switch_off("morning")

    assert triggers.switched == []


@pytest.mark.usefixtures("triggers")
def test_a_webhook_has_an_address_for_the_app_and_one_for_tests() -> None:
    response = _webhook()

    assert isinstance(response, AppWebhookResponse)
    assert response.url.endswith("/triggers/webhook/hook-1")
    assert response.test_url.endswith("/triggers/webhook-debug/hook-1")


@pytest.mark.parametrize("call", [_list, _switch_off, _webhook])
@pytest.mark.parametrize(
    ("error", "answer"),
    [
        (ConsoleAppNotFoundError(), NotFound),
        (AppTriggerNotFoundError(), AppTriggerNotFound),
        (WebhookTriggerNotFoundError(), WebhookNotFound),
    ],
)
def test_what_is_missing_is_named(
    triggers: _Triggers, call: Callable[[], object], error: Exception, answer: type[Exception]
) -> None:
    triggers.error = error

    with pytest.raises(answer):
        call()
