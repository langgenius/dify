"""Verify Native observation uses paged SDK reads and the exact cancellation endpoint."""

from hashlib import sha256
from uuid import uuid4

import httpx
import pytest
from dify_agent.client import Client

from clients.agent_backend.native_events import NativeAgentBackendEvents
from services.agent_calls.native_execution import NativeObservationUnavailableError


def test_reads_one_native_event_page_after_the_supplied_cursor() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/runs/child-id/events"
        assert request.url.params["after"] == "12-3"
        assert request.headers["Authorization"] == "Bearer token"
        return httpx.Response(200, json={"run_id": "child-id", "events": [], "next_cursor": "12-3"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as transport:
        client = Client(
            base_url="http://native.test", headers={"Authorization": "Bearer token"}, sync_http_client=transport
        )
        result = NativeAgentBackendEvents(client).read("child-id", after="12-3")

    assert result.run_id == "child-id"
    assert result.next_cursor == "12-3"


@pytest.mark.parametrize(("status", "run_missing"), [(404, True), (503, False), (None, False)])
def test_event_observation_distinguishes_a_missing_run_from_a_transient_failure(
    status: int | None, run_missing: bool
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if status is None:
            raise httpx.ReadTimeout("transport detail", request=request)
        return httpx.Response(status, json={"detail": "backend detail"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as transport:
        client = Client(base_url="http://native.test", sync_http_client=transport)
        with pytest.raises(NativeObservationUnavailableError) as error:
            NativeAgentBackendEvents(client).read("child-id", after="0-0")

    assert error.value.run_missing is run_missing
    assert str(error.value) == "native_observation_unavailable"


@pytest.mark.parametrize(("status", "accepted"), [(200, True), (409, False), (503, False), (None, False)])
def test_requests_stop_on_only_the_recorded_native_run(status: int | None, accepted: bool) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/runs/child-id/cancel"
        if status is None:
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(status, json={"run_id": "child-id", "status": "cancelled"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as transport:
        client = Client(base_url="http://native.test", sync_http_client=transport)
        assert NativeAgentBackendEvents(client).request_stop("child-id") is accepted


@pytest.mark.parametrize("status", [200, 404, 503])
def test_recovers_only_a_retained_native_admission(status: int) -> None:
    run_id = uuid4().hex
    key = f"agent-call-native:{uuid4()}"

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == f"/runs/admissions/{sha256(key.encode()).hexdigest()}"
        assert not request.content
        return httpx.Response(status, json={"run_id": run_id, "status": "running"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as transport:
        events = NativeAgentBackendEvents(Client(base_url="http://native.test", sync_http_client=transport))
        if status == 503:
            with pytest.raises(NativeObservationUnavailableError):
                events.find_execution(key)
        else:
            assert events.find_execution(key) == (run_id if status == 200 else None)


def test_recovery_rejects_malformed_native_run_identity() -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"run_id": "not-a-native-run-id", "status": "running"})

    with httpx.Client(transport=httpx.MockTransport(handle), trust_env=False) as transport:
        events = NativeAgentBackendEvents(Client(base_url="http://native.test", sync_http_client=transport))
        with pytest.raises(NativeObservationUnavailableError):
            events.find_execution("original-admission")
