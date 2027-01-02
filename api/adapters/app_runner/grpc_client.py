"""gRPC transport client and pooled channels for standalone ApplicationService and RuntimeInterface."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import closing, contextmanager
from threading import Lock
from urllib.parse import urlsplit

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1.application_pb2_grpc import ApplicationServiceStub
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
from libs.kms import KMSClient, get_kms_client

from .audit import rpc
from .balancing import ReplicaPool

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
_replicas: dict[tuple[str, bool], ReplicaPool] = {}


@contextmanager
def runner_channel(endpoint: str, *, app_id: str = "") -> Generator[grpc.Channel]:
    """Reuse a thread-safe HTTP/2 gRPC channel per endpoint; plaintext outside loopback requires opt-in."""
    address = urlsplit("//" + endpoint)
    if not address.hostname or not address.port or address.netloc != endpoint or "@" in endpoint:
        raise ValueError("Invalid runtime endpoint")
    insecure = address.hostname != "127.0.0.1" and dify_config.APP_RUNNER_ALLOW_INSECURE_CHANNEL
    pool_key = (endpoint, insecure)
    if dify_config.APP_RUNNER_DNS_DISCOVERY and address.hostname != "127.0.0.1":
        host = address.hostname

        def connect(addr: str) -> grpc.Channel:
            # Authenticate the configured Service, never the transient Pod IP.
            options = (*_CHANNEL_OPTIONS, ("grpc.default_authority", host))
            if insecure:
                return grpc.insecure_channel(addr, options=options)
            return grpc.secure_channel(
                addr, runtime_credentials(endpoint), options=(*options, ("grpc.ssl_target_name_override", host))
            )

        with _channel_pool_lock:
            if pool_key not in _replicas:
                _replicas[pool_key] = ReplicaPool(host, address.port, connect)
            pool = _replicas[pool_key]
        with pool.acquire(app_id) as channel:
            yield channel
        return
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


class GrpcApplication:
    """Client for the Runner application RPCs."""

    def __init__(
        self,
        channel: grpc.Channel,
        *,
        key: str,
        timeout: float = 130,
        kms_client: KMSClient | None = None,
    ) -> None:
        """Use a trusted caller-owned channel. No automatic failover or invocation retry."""
        if not key or not key.isascii() or not key.isprintable() or " " in key or timeout <= 0:
            raise ValueError("Invalid runner configuration")
        self._stub = ApplicationServiceStub(channel)
        self._metadata = ((INNER_API_KEY_HEADER, key),)
        self._typed = (*self._metadata, (EVENT_FORMAT_HEADER, EVENT_FORMAT_TYPED))
        self._timeout = timeout
        self._kms_client = kms_client

    def _with_run_token[T: (app.InvokeRequest, app.ResumeRunRequest)](self, request: T) -> T:
        """Mint and attach a run-scoped ES256 RunToken when KMS is configured."""
        if request.run_token:
            return request
        kms = self._kms_client if self._kms_client is not None else get_kms_client()
        if kms is None:
            return request
        if not request.run_id or not request.revision_id or not request.actor.tenant_id or not request.actor.user_id:
            return request
        token = kms.sign_run_token(
            run_id=request.run_id,
            tenant_id=request.actor.tenant_id,
            environment_id=request.actor.environment_id or DEFAULT_ENVIRONMENT_ID,
            app_id=request.app_id,
            revision_id=request.revision_id,
            generation=request.generation,
            user_id=request.actor.user_id,
        )
        signed = type(request)()
        signed.CopyFrom(request)
        signed.run_token = token
        return signed

    def health_check(self) -> app.HealthCheckResponse:
        return self._stub.HealthCheck(app.HealthCheckRequest(), metadata=self._metadata, timeout=5)

    def warmup(self, request: app.WarmupRequest) -> app.WarmupResponse:
        return self._stub.Warmup(request, metadata=self._metadata, timeout=15)

    def start(self, request: app.InvokeRequest) -> app.StartResponse:
        request = self._with_run_token(request)
        with rpc("Start", request, self._timeout) as call:
            response = self._stub.Start(request, metadata=self._metadata, timeout=self._timeout)
            if call is not None:
                call.receive(response)
            return response

    def observe_job(self, request: app.InvokeRequest, wait: float) -> Generator[app.ApplicationEvent]:
        """Bound OpenAPI's observation window. The admitted job outlives this RPC."""
        if wait <= 0:
            return
        attach = app.AttachStreamRequest(
            app_id=request.app_id, run_id=request.run_id, tenant_id=request.actor.tenant_id
        )
        try:
            yield from self._stream(attach, wait)
        except grpc.RpcError as exc:
            if exc.code() != grpc.StatusCode.DEADLINE_EXCEEDED:
                raise

    def stop(self, request: app.StopRequest) -> app.StopResponse:
        return self._stub.Stop(request, metadata=self._metadata, timeout=5)

    def attach_event_stream(self, request: app.AttachStreamRequest) -> Generator[app.ApplicationEvent]:
        if not request.app_id or not request.run_id:
            raise ValueError("Missing replay scope")
        yield from self._stream(request, self._timeout)

    def resume_run(self, request: app.ResumeRunRequest) -> Generator[app.ApplicationEvent]:
        request = self._with_run_token(request)
        stream = self._stub.ResumeRun(request, metadata=self._typed, timeout=self._timeout)
        try:
            yield from stream
        finally:
            stream.cancel()

    def invoke(self, request: app.InvokeRequest) -> app.InvokeResponse:
        request = self._with_run_token(request)
        with rpc("Invoke", request, self._timeout) as call:
            response = self._stub.Invoke(request, metadata=self._metadata, timeout=self._timeout)
            if call is not None:
                call.receive(response)
            return response

    def invoke_stream(self, request: app.InvokeRequest) -> Generator[app.ApplicationEvent]:
        yield from self._stream(self._with_run_token(request), self._timeout)

    def _stream(
        self, request: app.InvokeRequest | app.AttachStreamRequest, timeout: float
    ) -> Generator[app.ApplicationEvent]:
        """Forward typed events in order and cancel the RPC on completion, failure or consumer close."""
        method = "InvokeStream" if isinstance(request, app.InvokeRequest) else "AttachEventStream"
        with rpc(method, request, timeout) as call:
            stream = (
                self._stub.InvokeStream(request, metadata=self._typed, timeout=timeout)
                if isinstance(request, app.InvokeRequest)
                else self._stub.AttachEventStream(request, metadata=self._typed, timeout=timeout)
            )
            try:
                for event in stream:
                    if call is not None:
                        call.receive(event)
                    yield event
            finally:
                stream.cancel()

    def get_run_status(self, request: app.GetRunStatusRequest) -> app.RunStatusResponse:
        return self._stub.GetRunStatus(request, metadata=self._metadata, timeout=5)


@contextmanager
def runner_application(endpoint: str, key: str, *, app_id: str = "") -> Generator[GrpcApplication]:
    """Open a trusted Application channel for one call or stream."""
    with runner_channel(endpoint, app_id=app_id) as channel:
        yield GrpcApplication(channel, key=key)


class _ResumeHeader(BaseModel):
    generation: int = Field(strict=True, ge=0, lt=2**63)
    form_id: str
    form_ids: list[str] = Field(default_factory=list)
    attempt_id: str = ""


def resume_checkpoint(
    *,
    endpoint: str,
    key: str,
    header: _ResumeHeader,
    tenant_id: str,
    app_id: str,
    run_id: str,
    revision_id: str,
    pause_id: str,
    end_user_id: str,
    pause_type: PauseType,
) -> None:
    request = app.ResumeRunRequest(
        app_id=app_id,
        run_id=run_id,
        revision_id=revision_id,
        generation=header.generation,
        pause_id=pause_id,
        pause_type=pause_type,
        attempt_id=header.attempt_id,
        actor=app.ActorContext(
            tenant_id=tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=end_user_id,
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.SERVICE_API,
        ),
    )
    with runner_channel(endpoint, app_id=app_id) as channel:
        application = GrpcApplication(channel, key=key, timeout=5)
        with closing(application.resume_run(request)) as events:
            if next(events).WhichOneof("event") != WorkflowEventName.WORKFLOW_STARTED:
                raise RuntimeError("Runner did not confirm checkpoint resume")
