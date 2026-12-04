"""Nonblocking event pages and exact-run cancellation for Native Calls."""

from dify_agent.client import Client, DifyAgentClientError, DifyAgentHTTPError
from dify_agent.protocol import CancelRunRequest, RunEventsResponse

from services.agent_calls.native_execution import NativeObservationUnavailableError


class NativeAgentBackendEvents:
    """Use the existing authenticated Agent native run and event endpoints."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def read(self, execution_ref: str, *, after: str) -> RunEventsResponse:
        """Read one page without holding a worker slot open for the child lifetime."""
        try:
            return self._client.get_events_sync(execution_ref, after=after)
        except DifyAgentHTTPError as exc:
            raise NativeObservationUnavailableError(run_missing=exc.status_code == 404) from exc
        except DifyAgentClientError as exc:
            raise NativeObservationUnavailableError() from exc

    def request_stop(self, execution_ref: str) -> bool:
        """Request cancellation. Only a later terminal event confirms the result."""
        try:
            self._client.cancel_run_sync(execution_ref, request=CancelRunRequest(reason="parent_stop_requested"))
            return True
        except DifyAgentHTTPError as exc:
            # A terminal may have already won the race. Keep reading its events.
            return exc.status_code == 409
        except DifyAgentClientError:
            return False
