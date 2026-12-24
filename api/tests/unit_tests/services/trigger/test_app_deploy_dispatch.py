"""Enterprise admission preserves dispatch identity and isolates target/results."""

from dataclasses import dataclass
from typing import Protocol, override

import httpx
import pytest
from celery import Celery
from celery.exceptions import Retry
from kombu.exceptions import OperationalError
from pydantic import ValidationError

from core.plugin.entities.plugin_daemon import CredentialType
from core.plugin.entities.request import TriggerInvokeEventResponse
from core.trigger.entities.entities import Subscription
from core.workflow.nodes.trigger_plugin.entities import TriggerEventNodeData
from services.errors.enterprise import EnterpriseAPIError, EnterpriseAPINotFoundError
from services.trigger import app_deploy_dispatch as service
from services.trigger.event_service import PreparedTriggerEvent, TriggerEventDefinition, TriggerEventService
from services.trigger.subscription_query_service import TriggerSubscriptionQueryService, TriggerSubscriptionRuntime
from services.workflow.entities import PluginTriggerDispatchData
from tasks import app_deploy_trigger_tasks as tasks


class _RunnableTask(Protocol):
    def run(self, payload: dict[str, object]) -> object: ...


class _RecordingEnterpriseRequest:
    def __init__(
        self,
        *,
        result: dict[str, object] | None = None,
        error: Exception | None = None,
        outcomes: list[dict[str, object] | Exception] | None = None,
    ) -> None:
        self.result = result
        self.error = error
        self.outcomes = list(outcomes) if outcomes is not None else None
        self.calls: list[tuple[str, dict[str, object]]] = []

    def __call__(self, endpoint: str, payload: dict[str, object]) -> dict[str, object] | None:
        self.calls.append((endpoint, payload))
        if self.error is not None:
            raise self.error
        if self.outcomes is not None:
            outcome = self.outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return self.result


class _RaisingSendRequest:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def __call__(
        self,
        method: str,
        endpoint: str,
        *,
        json: dict[str, object] | None = None,
        timeout: float | None = None,
        raise_for_status: bool = False,
    ) -> dict[str, object]:
        del method, endpoint, json, timeout, raise_for_status
        raise self.error


class _RecordingTargetEnqueue:
    def __init__(self) -> None:
        self.calls: list[tuple[dict[str, object], dict[str, object], int | None]] = []

    def __call__(
        self,
        dispatch: dict[str, object],
        target_payload: dict[str, object],
        requery_attempt: int | None = None,
    ) -> None:
        self.calls.append((dispatch, target_payload, requery_attempt))


class _RecordingResultEnqueue:
    def __init__(self) -> None:
        self.calls: list[tuple[dict[str, object], int | None]] = []

    def __call__(self, result: dict[str, object], requery_attempt: int | None = None) -> None:
        self.calls.append((result, requery_attempt))


class _RecordingInvokeTarget:
    def __init__(self, *, result: dict[str, object] | None = None, error: Exception | None = None) -> None:
        self.result = result if result is not None else {}
        self.error = error
        self.calls: list[
            tuple[
                PluginTriggerDispatchData,
                service.PluginTarget,
                TriggerSubscriptionQueryService,
                TriggerEventService,
            ]
        ] = []

    def __call__(
        self,
        dispatch: PluginTriggerDispatchData,
        target: service.PluginTarget,
        *,
        subscriptions: TriggerSubscriptionQueryService,
        events: TriggerEventService,
    ) -> dict[str, object]:
        self.calls.append((dispatch, target, subscriptions, events))
        if self.error is not None:
            raise self.error
        return self.result


class _RecordingRequeryEnqueue:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[dict[str, object], int], int]] = []

    def __call__(self, *, args: tuple[dict[str, object], int], countdown: int) -> None:
        self.calls.append((args, countdown))


@dataclass(frozen=True, slots=True)
class _TriggerServices:
    subscriptions: TriggerSubscriptionQueryService
    events: TriggerEventService


@dataclass(frozen=True, slots=True)
class _ApplicationServices:
    triggers: _TriggerServices


def _make_subscription(*, provider_id: str, user_id: str) -> TriggerSubscriptionRuntime:
    return TriggerSubscriptionRuntime(
        id="subscription",
        tenant_id="tenant",
        user_id=user_id,
        provider_id=provider_id,
        endpoint_id="endpoint",
        credential_type=CredentialType.API_KEY,
        credentials={},
        subscription=Subscription(expires_at=0, endpoint="", parameters={}, properties={}),
    )


class _RecordingSubscriptionQuery(TriggerSubscriptionQueryService):
    def __init__(self, result: TriggerSubscriptionRuntime | None) -> None:
        self.result = result
        self.calls: list[dict[str, str]] = []

    @override
    def get_for_execution(self, *, tenant_id: str, subscription_id: str) -> TriggerSubscriptionRuntime | None:
        self.calls.append({"tenant_id": tenant_id, "subscription_id": subscription_id})
        return self.result


class _RecordingEventService(TriggerEventService):
    def __init__(self) -> None:
        self.prepare_calls: list[dict[str, object]] = []
        self.invoke_calls: list[dict[str, object]] = []

    @override
    def prepare(
        self, *, subscription: TriggerSubscriptionRuntime, event_name: str, request_id: str
    ) -> PreparedTriggerEvent:
        self.prepare_calls.append({"subscription": subscription, "event_name": event_name, "request_id": request_id})
        return PreparedTriggerEvent(
            subscription=subscription,
            event_name=event_name,
            definition=TriggerEventDefinition(
                plugin_unique_identifier="plugin@current",
                provider_name="provider",
                icon="",
                icon_dark="",
                parameters={},
            ),
            raw_request=b"",
            payload={},
        )

    @override
    def invoke(
        self, *, event: PreparedTriggerEvent, user_id: str, node_data: TriggerEventNodeData
    ) -> TriggerInvokeEventResponse:
        self.invoke_calls.append({"event": event, "user_id": user_id, "node_data": node_data})
        return TriggerInvokeEventResponse(variables={"ok": True})


@pytest.fixture
def payload() -> dict[str, object]:
    return {
        "user_id": "untrusted-user",
        "tenant_id": "tenant",
        "endpoint_id": "endpoint",
        "provider_id": "provider",
        "subscription_id": "subscription",
        "timestamp": 123,
        "events": ["push", "push"],
        "request_id": "trigger_request_123_abcdef012345",
    }


@pytest.fixture
def node_payload() -> dict[str, object]:
    return {
        "type": "trigger-plugin",
        "title": "hook",
        "plugin_id": "plugin",
        "provider_id": "provider",
        "event_name": "push",
        "subscription_id": "subscription",
        "plugin_unique_identifier": "plugin@old",
        "event_parameters": {"filter": {"type": "constant", "value": "deployed"}},
        "future_dsl_field": {"preserved": True},
    }


@pytest.fixture
def target(node_payload: dict[str, object]) -> dict[str, object]:
    return {
        "trigger_id": "trigger",
        "revision_id": "revision",
        "event_key": "event-key",
        "admission_epoch": "7",
        "node": node_payload,
    }


def test_dispatch_fans_out_independent_targets(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, object], target: dict[str, object]
) -> None:
    request = _RecordingEnterpriseRequest(
        result={"data": [target, target | {"trigger_id": "second", "admission_epoch": "42"}]}
    )
    enqueue = _RecordingTargetEnqueue()
    monkeypatch.setattr(tasks, "enterprise_request", request)
    monkeypatch.setattr(tasks.invoke_deployed_trigger, "delay", enqueue)
    tasks.dispatch_deployed_triggers.run(payload)
    assert request.calls == [("/app-deploy/triggers/plugin/targets", payload)]
    assert [target_item["trigger_id"] for _, target_item, _ in enqueue.calls] == ["trigger", "second"]
    assert [target_item["admission_epoch"] for _, target_item, _ in enqueue.calls] == ["7", "42"]
    assert enqueue.calls[0][1]["node"] == target["node"]


@pytest.mark.parametrize("failure", [False, True, "empty"])
def test_target_submits_variables_or_error_independently(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, object], target: dict[str, object], failure: bool | str
) -> None:
    error = ValueError("plugin failed") if failure is True else TimeoutError() if failure == "empty" else None
    invoke = _RecordingInvokeTarget(result={"variables": {"count": 17}, "cancelled": False}, error=error)
    enqueue = _RecordingResultEnqueue()
    triggers = _TriggerServices(subscriptions=_RecordingSubscriptionQuery(None), events=_RecordingEventService())
    monkeypatch.setattr(tasks, "application_services", lambda: _ApplicationServices(triggers=triggers))
    monkeypatch.setattr(tasks, "invoke_target", invoke)
    monkeypatch.setattr(tasks.submit_deployed_trigger_result, "delay", enqueue)
    tasks.invoke_deployed_trigger.run(payload, target)
    assert invoke.calls[0][2:] == (triggers.subscriptions, triggers.events)
    result, _ = enqueue.calls[0]
    assert result["trigger_id"] == "trigger"
    assert result["event_key"] == "event-key"
    assert result["admission_epoch"] == "7"
    assert "node" not in result
    if failure is True:
        assert result["error"] == "plugin failed"
        assert "variables" not in result
    elif failure == "empty":
        assert result["error"] == "TimeoutError"
        assert "variables" not in result
    else:
        assert result["variables"] == {"count": 17}
        assert "error" not in result


@pytest.mark.parametrize("epoch", ["0", "1", "18446744073709551615"])
def test_plugin_target_accepts_decimal_admission_epoch(target: dict[str, object], epoch: str) -> None:
    parsed = service.PluginTarget.model_validate(target | {"admission_epoch": epoch})
    assert parsed.admission_epoch == epoch
    assert parsed.model_dump(mode="json")["admission_epoch"] == epoch


@pytest.mark.parametrize("invalid_epoch", [None, "", "abc", "-1", "1.5", " 7 ", 7])
def test_plugin_target_rejects_invalid_admission_epoch(target: dict[str, object], invalid_epoch: object) -> None:
    candidate = dict(target)
    if invalid_epoch is None:
        candidate.pop("admission_epoch")
    else:
        candidate["admission_epoch"] = invalid_epoch
    with pytest.raises(ValidationError):
        service.PluginTarget.model_validate(candidate)


@pytest.mark.parametrize(("subscription_id", "owner"), [("subscription", "owner"), ("other", "second-owner")])
def test_current_plugin_version_and_subscription_owner_are_used(
    payload: dict[str, object],
    target: dict[str, object],
    node_payload: dict[str, object],
    subscription_id: str,
    owner: str,
) -> None:
    """For each matching dispatch, prepare the selected subscription and invoke as its stored owner."""
    payload["subscription_id"] = node_payload["subscription_id"] = subscription_id
    subscription = _make_subscription(provider_id="provider", user_id=owner)
    subscriptions = _RecordingSubscriptionQuery(subscription)
    events = _RecordingEventService()
    result = service.invoke_target(
        PluginTriggerDispatchData.model_validate(payload),
        service.PluginTarget.model_validate(target),
        subscriptions=subscriptions,
        events=events,
    )
    assert result["variables"] == {"ok": True}
    assert subscriptions.calls == [{"tenant_id": "tenant", "subscription_id": subscription_id}]
    assert events.prepare_calls[0]["subscription"] is subscription
    assert events.invoke_calls[0]["user_id"] == owner
    node_data = events.invoke_calls[0]["node_data"]
    assert isinstance(node_data, TriggerEventNodeData)
    assert node_data.event_parameters["filter"].value == "deployed"


@pytest.mark.parametrize("field", ["subscription_id", "provider_id", "event_name"])
def test_mismatched_identity_never_loads_credentials(
    payload: dict[str, object], target: dict[str, object], node_payload: dict[str, object], field: str
) -> None:
    """Reject a node outside the admitted dispatch before loading subscriptions."""
    subscriptions = _RecordingSubscriptionQuery(None)
    events = _RecordingEventService()
    node_payload[field] = "other"
    with pytest.raises(ValueError, match="does not match"):
        service.invoke_target(
            PluginTriggerDispatchData.model_validate(payload),
            service.PluginTarget.model_validate(target),
            subscriptions=subscriptions,
            events=events,
        )
    assert subscriptions.calls == []
    assert events.prepare_calls == []


@pytest.mark.parametrize("subscription", [None, _make_subscription(provider_id="different", user_id="owner")])
def test_missing_or_changed_subscription_rejects_execution(
    payload: dict[str, object], target: dict[str, object], subscription: TriggerSubscriptionRuntime | None
) -> None:
    """A matching node cannot execute after its subscription disappears or changes providers."""
    subscriptions = _RecordingSubscriptionQuery(subscription)
    events = _RecordingEventService()
    with pytest.raises(ValueError, match="Subscription not found"):
        service.invoke_target(
            PluginTriggerDispatchData.model_validate(payload),
            service.PluginTarget.model_validate(target),
            subscriptions=subscriptions,
            events=events,
        )
    assert events.prepare_calls == []
    assert events.invoke_calls == []


@pytest.mark.parametrize("task", [tasks.dispatch_deployed_triggers, tasks.submit_deployed_trigger_result])
def test_missing_completes(monkeypatch: pytest.MonkeyPatch, payload: dict[str, object], task: _RunnableTask) -> None:
    monkeypatch.setattr(service.EnterpriseRequest, "send_request", _RaisingSendRequest(EnterpriseAPINotFoundError()))
    task.run(payload)


def test_result_conflict_requeries_original_dispatch_with_bound(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, object]
) -> None:
    monkeypatch.setattr(
        tasks, "enterprise_request", _RecordingEnterpriseRequest(error=EnterpriseAPIError(status_code=409))
    )
    enqueue = _RecordingRequeryEnqueue()
    monkeypatch.setattr(tasks.dispatch_deployed_triggers, "apply_async", enqueue)
    tasks.submit_deployed_trigger_result.run(
        payload | {"trigger_id": "trigger", "admission_epoch": "7", "variables": {}}
    )
    assert enqueue.calls == [((payload, 1), 30)]

    enqueue.calls.clear()
    tasks.submit_deployed_trigger_result.run(
        payload | {"trigger_id": "trigger", "admission_epoch": "7", "variables": {}},
        requery_attempt=tasks.MAX_CONFLICT_REQUERIES,
    )
    assert enqueue.calls == []


def test_admission_conflict_retries(monkeypatch: pytest.MonkeyPatch, payload: dict[str, object]) -> None:
    monkeypatch.setattr(
        tasks, "enterprise_request", _RecordingEnterpriseRequest(error=EnterpriseAPIError(status_code=409))
    )
    with pytest.raises(service.RetryableDispatchError):
        tasks.dispatch_deployed_triggers.run(payload)


@pytest.mark.parametrize("status", [400, 401, 403, 500, 502, 503])
def test_server_errors_retry_and_client_errors_stop(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, object], status: int
) -> None:
    monkeypatch.setattr(
        service.EnterpriseRequest,
        "send_request",
        _RaisingSendRequest(EnterpriseAPIError(status_code=status)),
    )
    expected = service.RetryableDispatchError if status >= 500 else EnterpriseAPIError
    with pytest.raises(expected):
        tasks.submit_deployed_trigger_result.run(payload)


@pytest.mark.parametrize("base", ["http://enterprise", "http://enterprise/inner/api"])
@pytest.mark.parametrize("endpoint", ["targets", "results"])
def test_relative_path_preserves_helm_base_and_explicit_timeout(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, object], base: str, endpoint: str
) -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": []} if endpoint == "targets" else {})

    transport = httpx.MockTransport(handle)
    monkeypatch.setattr(service.EnterpriseRequest, "base_url", base)
    with httpx.Client(transport=transport) as client:
        monkeypatch.setattr(service.EnterpriseRequest, "_get_client", lambda: client)
        if endpoint == "results":
            assert tasks.submit_deployed_trigger_result.run(payload) is None
        else:
            assert service.enterprise_request(f"/app-deploy/triggers/plugin/{endpoint}", payload) == {"data": []}
    assert str(requests[0].url) == f"{base}/app-deploy/triggers/plugin/{endpoint}"
    assert requests[0].extensions["timeout"] == {"connect": 30.0, "read": 30.0, "write": 30.0, "pool": 30.0}


def test_tasks_registered_with_late_ack_and_transport_retry() -> None:
    app = Celery(
        "enterprise-plugin-registration",
        broker="memory://",
        include=["tasks.app_deploy_trigger_tasks"],
        set_as_current=False,
    )
    try:
        app.loader.import_default_modules()
        for name in ("dispatch_deployed_triggers", "invoke_deployed_trigger", "submit_deployed_trigger_result"):
            task = app.tasks[f"tasks.app_deploy_trigger_tasks.{name}"]
            assert task.acks_late is True
            assert task.reject_on_worker_lost is True
            assert task.queue == "triggered_workflow_dispatcher"
            assert task.autoretry_for == (service.RetryableDispatchError, httpx.TransportError, OperationalError)
            assert task.max_retries == 8
    finally:
        app.close()


def test_result_delivery_retries_same_result_without_reinvoking_plugin(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, object]
) -> None:
    result = payload | {"trigger_id": "trigger", "revision_id": "revision", "event_key": "event", "variables": {}}
    send = _RecordingEnterpriseRequest(outcomes=[service.RetryableDispatchError("unavailable"), {"success": True}])
    invoke = _RecordingInvokeTarget()
    monkeypatch.setattr(tasks, "enterprise_request", send)
    monkeypatch.setattr(tasks, "invoke_target", invoke)
    previous = tasks.submit_deployed_trigger_result.app
    app = Celery("result-retry", broker="memory://", set_as_current=False)
    app.set_current()
    try:
        signature = tasks.submit_deployed_trigger_result.signature(args=(result,))
        with pytest.raises(Retry) as raised:
            signature.apply(throw=True)
        assert raised.value.when == 30
        assert raised.value.sig.args == (result,)
        assert raised.value.sig.apply(throw=True).successful()
        assert len(send.calls) == 2
        assert invoke.calls == []
    finally:
        previous.set_current()
        app.close()
