"""Internal host access. The shared service key travels only in gRPC metadata."""

from __future__ import annotations

from collections import namedtuple
from collections.abc import Callable, Iterator
from contextlib import contextmanager
import threading

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as runtime

_MAX_MESSAGE_BYTES = 8 << 20
_CHANNEL_OPTIONS = (
    ("grpc.lb_policy_name", "round_robin"),
    ("grpc.max_receive_message_length", _MAX_MESSAGE_BYTES),
    ("grpc.max_send_message_length", _MAX_MESSAGE_BYTES),
)


class _ClientCallDetails(
    namedtuple(
        "_ClientCallDetails",
        ("method", "timeout", "metadata", "credentials", "wait_for_ready", "compression"),
    ),
    grpc.ClientCallDetails,
):
    pass


class _InnerKeyInterceptor(
    grpc.UnaryUnaryClientInterceptor,
    grpc.UnaryStreamClientInterceptor,
    grpc.StreamUnaryClientInterceptor,
    grpc.StreamStreamClientInterceptor,
):
    def __init__(self, metadata_fn: Callable[[], tuple[tuple[str, str], ...]]) -> None:
        self._metadata_fn = metadata_fn

    def _with_metadata(self, details: grpc.ClientCallDetails) -> grpc.ClientCallDetails:
        existing = tuple(details.metadata) if details.metadata is not None else ()
        return _ClientCallDetails(
            details.method,
            details.timeout,
            (*existing, *self._metadata_fn()),
            details.credentials,
            details.wait_for_ready,
            details.compression,
        )

    def intercept_unary_unary(self, continuation, client_call_details, request):
        return continuation(self._with_metadata(client_call_details), request)

    def intercept_unary_stream(self, continuation, client_call_details, request):
        return continuation(self._with_metadata(client_call_details), request)

    def intercept_stream_unary(self, continuation, client_call_details, request_iterator):
        return continuation(self._with_metadata(client_call_details), request_iterator)

    def intercept_stream_stream(self, continuation, client_call_details, request_iterator):
        return continuation(self._with_metadata(client_call_details), request_iterator)


class GrpcRuntimeClient:
    """One authenticated channel per worker; binds run_token per execution via run_scope."""

    def __init__(
        self,
        target: str,
        credentials: grpc.ChannelCredentials | None,
        inner_key: str,
        *,
        run_token: str = "",
    ) -> None:
        if not inner_key or not inner_key.isascii() or not inner_key.isprintable() or " " in inner_key:
            raise ValueError("INNER_API_KEY is required")
        self._inner_key = inner_key
        self._token_lock = threading.Lock()
        self._run_token = run_token

        if credentials is not None:

            def authenticate(_context, callback):
                callback(self._auth_metadata(), None)

            auth = grpc.composite_channel_credentials(
                credentials, grpc.metadata_call_credentials(authenticate)
            )
            self._raw_channel = grpc.secure_channel(target, auth, options=_CHANNEL_OPTIONS)
            self._channel: grpc.Channel = self._raw_channel
        else:
            self._raw_channel = grpc.insecure_channel(target, options=_CHANNEL_OPTIONS)
            self._channel = grpc.intercept_channel(
                self._raw_channel, _InnerKeyInterceptor(self._auth_metadata)
            )

        self.discovery = runtime.RuntimeDiscoveryServiceStub(self._channel)
        self.revision = runtime.RevisionServiceStub(self._channel)
        self.state = runtime.ExecutionStateServiceStub(self._channel)
        self.pause = runtime.PauseServiceStub(self._channel)
        self.model = runtime.ModelServiceStub(self._channel)
        self.knowledge = runtime.KnowledgeServiceStub(self._channel)
        self.compute = runtime.ToolAndComputeServiceStub(self._channel)

    def _auth_metadata(self) -> tuple[tuple[str, str], ...]:
        with self._token_lock:
            token = self._run_token
        if token:
            return (("x-inner-api-key", self._inner_key), ("authorization", f"Bearer {token}"))
        return (("x-inner-api-key", self._inner_key),)

    def set_run_token(self, token: str) -> None:
        with self._token_lock:
            self._run_token = token

    @contextmanager
    def run_scope(self, token: str) -> Iterator[None]:
        """Attach a run-scoped Bearer token for the duration of a single execution."""
        with self._token_lock:
            previous = self._run_token
            self._run_token = token
        try:
            yield
        finally:
            with self._token_lock:
                self._run_token = previous

    def close(self) -> None:
        """Release this run's channel and cancel outstanding callbacks."""
        self._raw_channel.close()
