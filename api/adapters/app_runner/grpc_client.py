"""gRPC transport client and pooled channels for standalone ApplicationService and RuntimeInterface."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import closing, contextmanager
from threading import Lock
from urllib.parse import urlsplit

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1.application_pb2_grpc import ApplicationServiceStub
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_runner_core.constants import (
    DEFAULT_ENVIRONMENT_ID,
    EVENT_FORMAT_HEADER,
    EVENT_FORMAT_TYPED,
    INNER_API_KEY_HEADER,
    PauseType,
    WorkflowEventName,
)
from pydantic import BaseModel, Field

from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom

_CHANNEL_OPTIONS = (
    ("grpc.max_receive_message_length", 8 << 20),
    ("grpc.max_send_message_length", 8 << 20),
)


def runtime_credentials(endpoint: str) -> grpc.ChannelCredentials:
    """Reject malformed configured addresses and require TLS outside IPv4 loopback."""
    address = urlsplit("//" + endpoint)
    if not address.hostname or not address.port or address.netloc != endpoint or "@" in endpoint:
        raise ValueError("Invalid runtime endpoint")
    return grpc.local_channel_credentials() if address.hostname == "127.0.0.1" else grpc.ssl_channel_credentials()


_channel_pool_lock = Lock()
_channel_pool: dict[tuple[str, bool], grpc.Channel] = {}


@contextmanager
def runner_channel(endpoint: str) -> Generator[grpc.Channel]:
    """Reuse a thread-safe HTTP/2 gRPC channel per endpoint; plaintext outside loopback requires opt-in."""
    address = urlsplit("//" + endpoint)
    if not address.hostname or not address.port or address.netloc != endpoint or "@" in endpoint:
        raise ValueError("Invalid runtime endpoint")
    insecure = address.hostname != "127.0.0.1" and dify_config.APP_RUNNER_ALLOW_INSECURE_CHANNEL
    pool_key = (endpoint, insecure)
    with _channel_pool_lock:
        channel = _channel_pool.get(pool_key)
        if channel is None:
            channel = (
                grpc.insecure_channel(endpoint, options=_CHANNEL_OPTIONS)
                if insecure
                else grpc.secure_channel(endpoint, runtime_credentials(endpoint), options=_CHANNEL_OPTIONS)
            )
            _channel_pool[pool_key] = channel
    yield channel


def runtime_client(endpoint: str, key: str) -> GrpcRuntimeClient:
    """Open an authenticated channel to the configured host. Non-loopback connections require TLS or opt-in."""
    address = urlsplit("//" + endpoint)
    if not address.hostname or not address.port or address.netloc != endpoint or "@" in endpoint:
        raise ValueError("Invalid runtime endpoint")
    if address.hostname != "127.0.0.1" and dify_config.APP_RUNNER_ALLOW_INSECURE_CHANNEL:
        return GrpcRuntimeClient(endpoint, None, key)
    return GrpcRuntimeClient(endpoint, runtime_credentials(endpoint), key)


class GrpcApplication:
    """gRPC adapter implementing Application, Starter, Stopper, Resumer, Replay, and WarmupProbe."""

    def __init__(self, channel: grpc.Channel, *, key: str, timeout: float = 130) -> None:
        """Use a trusted caller-owned channel. No automatic failover or invocation retry."""
        if not key or not key.isascii() or not key.isprintable() or " " in key or timeout <= 0:
            raise ValueError("Invalid runner configuration")
        self._stub = ApplicationServiceStub(channel)
        self._metadata = ((INNER_API_KEY_HEADER, key),)
        self._typed = (*self._metadata, (EVENT_FORMAT_HEADER, EVENT_FORMAT_TYPED))
        self._timeout = timeout

    def health_check(self) -> app.HealthCheckResponse:
        return self._stub.HealthCheck(app.HealthCheckRequest(), metadata=self._metadata, timeout=5)

    def warmup(self, request: app.WarmupRequest) -> app.WarmupResponse:
        return self._stub.Warmup(request, metadata=self._metadata, timeout=15)

    def start(self, request: app.InvokeRequest) -> app.StartResponse:
        return self._stub.Start(request, metadata=self._metadata, timeout=self._timeout)

    def stop(self, request: app.StopRequest) -> app.StopResponse:
        return self._stub.Stop(request, metadata=self._metadata, timeout=5)

    def attach_event_stream(self, request: app.AttachStreamRequest) -> Generator[app.ApplicationEvent]:
        if not request.app_id or not request.run_id:
            raise ValueError("Missing replay scope")
        stream = self._stub.AttachEventStream(request, metadata=self._typed, timeout=self._timeout)
        try:
            yield from stream
        finally:
            stream.cancel()

    def resume_run(self, request: app.ResumeRunRequest) -> Generator[app.ApplicationEvent]:
        stream = self._stub.ResumeRun(request, metadata=self._typed, timeout=self._timeout)
        try:
            yield from stream
        finally:
            stream.cancel()

    def invoke(self, request: app.InvokeRequest) -> app.InvokeResponse:
        return self._stub.Invoke(request, metadata=self._metadata, timeout=self._timeout)

    def invoke_stream(self, request: app.InvokeRequest) -> Generator[app.ApplicationEvent]:
        stream = self._stub.InvokeStream(request, metadata=self._typed, timeout=self._timeout)
        try:
            yield from stream
        finally:
            stream.cancel()

    def get_run_status(self, request: app.GetRunStatusRequest) -> app.RunStatusResponse:
        return self._stub.GetRunStatus(request, metadata=self._metadata, timeout=5)


@contextmanager
def runner_application(endpoint: str, key: str) -> Generator[GrpcApplication]:
    """Open a trusted Application channel for one call or stream."""
    with runner_channel(endpoint) as channel:
        yield GrpcApplication(channel, key=key)


class _ResumeHeader(BaseModel):
    generation: int = Field(strict=True, ge=0, lt=2**63)
    form_id: str
    form_ids: list[str] = Field(default_factory=list)
    attempt_id: str = ""


def resume_approval(
    *,
    endpoint: str,
    key: str,
    checkpoint: bytes,
    form_ids: frozenset[str],
    tenant_id: str,
    app_id: str,
    revision_id: str,
    run_id: str,
    pause_id: str,
    end_user_id: str,
) -> None:
    """Dispatch an existing standalone approval to the configured runner without claiming locally."""
    header = _ResumeHeader.model_validate_json(checkpoint)
    expected = frozenset(header.form_ids) if header.form_ids else frozenset({header.form_id})
    if not expected or not expected <= form_ids:
        raise ValueError("Approval does not match the settled form")
    request = app.ResumeRunRequest(
        app_id=app_id,
        run_id=run_id,
        revision_id=revision_id,
        generation=header.generation,
        pause_id=pause_id,
        pause_type=PauseType.HITL_REQUIRED,
        attempt_id=header.attempt_id,
        actor=app.ActorContext(
            tenant_id=tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=end_user_id,
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.SERVICE_API,
        ),
    )
    with runner_channel(endpoint) as channel:
        application = GrpcApplication(channel, key=key, timeout=5)
        with closing(application.resume_run(request)) as events:
            if next(events).WhichOneof("event") != WorkflowEventName.WORKFLOW_STARTED:
                raise RuntimeError("Runner did not confirm approval resume")
