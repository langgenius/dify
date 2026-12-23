"""A workflow app's triggers and webhook addresses over the open API."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

import pytest

from controllers.openapi import app_triggers
from controllers.openapi._errors import AppTriggerNotFound, WebhookNotFound
from controllers.openapi._models import AppTriggerListResponse, AppTriggerPatch, AppTriggerRow, AppWebhookResponse
from controllers.openapi.app_triggers import AppTriggerApi, AppTriggersApi, AppWebhookApi
from machinery.context import RequestContext
from models.enums import AppTriggerStatus
from services.trigger.app_trigger_store import (
    AppTriggerNotFoundError,
    AppTriggerRecord,
    WebhookTriggerNotFoundError,
    WebhookTriggerRecord,
)
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_TRIGGER_ID = "11111111-1111-4111-8111-111111111111"
_AT = datetime(2026, 12, 22)
_TRIGGER = AppTriggerRecord(
    id=_TRIGGER_ID,
    trigger_type="trigger-webhook",
    title="Order placed",
    node_id="hook",
    provider_name=None,
    status=AppTriggerStatus.ENABLED,
    created_at=_AT,
    updated_at=_AT,
)


@dataclass
class _Triggers:
    trigger: AppTriggerRecord = _TRIGGER

    def list_triggers(self, context: RequestContext, app_id: str) -> tuple[AppTriggerRecord, ...]:
        assert (context, app_id) == (_CONTEXT, "app-1")
        return (self.trigger,)

    def set_enabled(self, context: RequestContext, app_id: str, trigger_id: str, *, enabled: bool) -> AppTriggerRecord:
        assert (context, app_id) == (_CONTEXT, "app-1")
        if trigger_id != self.trigger.id:
            raise AppTriggerNotFoundError
        self.trigger = replace(self.trigger, status=AppTriggerStatus.ENABLED if enabled else AppTriggerStatus.DISABLED)
        return self.trigger

    def get_webhook(self, context: RequestContext, app_id: str, node_id: str) -> WebhookTriggerRecord:
        assert (context, app_id) == (_CONTEXT, "app-1")
        if node_id != self.trigger.node_id:
            raise WebhookTriggerNotFoundError
        return WebhookTriggerRecord(id="record-1", webhook_id="hook-code", node_id=node_id, created_at=_AT)


@dataclass
class _Apps:
    triggers: _Triggers = field(default_factory=_Triggers)


@dataclass
class _Services:
    apps: _Apps = field(default_factory=_Apps)


@pytest.fixture(autouse=True)
def services(monkeypatch: pytest.MonkeyPatch) -> _Services:
    services = _Services()
    monkeypatch.setattr(app_triggers, "application_services", lambda: services)
    return services


def _call(view: Callable[..., object], api: object, **kwargs: object) -> object:
    return openapi_handler(view)(api, _CONTEXT, app_id="app-1", **kwargs)


def _switch(trigger_id: str, *, enabled: bool) -> object:
    return _call(AppTriggerApi.patch, AppTriggerApi(), trigger_id=trigger_id, body=AppTriggerPatch(enabled=enabled))


def test_a_trigger_can_be_found_and_turned_off_and_on() -> None:
    listed = _call(AppTriggersApi.get, AppTriggersApi())
    assert isinstance(listed, AppTriggerListResponse)
    assert [(row.id, row.type, row.node_id, row.status) for row in listed.data] == [
        (_TRIGGER_ID, "trigger-webhook", "hook", "enabled")
    ]

    stopped = _switch(_TRIGGER_ID, enabled=False)
    assert isinstance(stopped, AppTriggerRow)
    assert stopped.status == "disabled"
    started = _switch(_TRIGGER_ID, enabled=True)
    assert isinstance(started, AppTriggerRow)
    assert started.status == "enabled"


@pytest.mark.parametrize("trigger_id", ["22222222-2222-4222-8222-222222222222", "not-an-id"])
def test_an_unknown_trigger_names_where_to_find_the_ids(trigger_id: str) -> None:
    with pytest.raises(AppTriggerNotFound, match="No published trigger"):
        _switch(trigger_id, enabled=False)


def test_a_webhook_step_has_one_address_for_real_and_one_for_tests() -> None:
    webhook = _call(AppWebhookApi.get, AppWebhookApi(), node_id="hook")

    assert isinstance(webhook, AppWebhookResponse)
    assert webhook.url.endswith("/triggers/webhook/hook-code")
    assert webhook.test_url.endswith("/triggers/webhook-debug/hook-code")


def test_another_step_has_no_address() -> None:
    with pytest.raises(WebhookNotFound):
        _call(AppWebhookApi.get, AppWebhookApi(), node_id="start")
