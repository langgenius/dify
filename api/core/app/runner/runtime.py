"""Scoped RuntimeInterface callbacks for the in-process workflow runner."""

import hashlib
from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from threading import Lock
from urllib.parse import urlsplit

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_runner_core.constants import DEFAULT_ENVIRONMENT_ID, PauseType, WorkflowEventName
from pydantic import BaseModel, Field

from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom, WorkflowAppGenerateEntity
from core.app.runner.application import GrpcApplication


def _credentials(endpoint: str) -> grpc.ChannelCredentials:
    """Reject malformed configured addresses and require TLS outside IPv4 loopback."""
    address = urlsplit("//" + endpoint)
    if not address.hostname or not address.port or address.netloc != endpoint or "@" in endpoint:
        raise ValueError("Invalid runtime endpoint")
    return grpc.local_channel_credentials() if address.hostname == "127.0.0.1" else grpc.ssl_channel_credentials()


_channel_pool_lock = Lock()
_channel_pool: dict[tuple[str, bool], grpc.Channel] = {}


@contextmanager
def _runner_channel(endpoint: str) -> Generator[grpc.Channel]:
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
                grpc.insecure_channel(endpoint)
                if insecure
                else grpc.secure_channel(endpoint, _credentials(endpoint))
            )
            _channel_pool[pool_key] = channel
    yield channel


def _client(endpoint: str, key: str) -> GrpcRuntimeClient:
    """Open an authenticated channel to the configured host. Non-loopback connections require TLS."""
    return GrpcRuntimeClient(endpoint, _credentials(endpoint), key)


@contextmanager
def runner_application(endpoint: str, key: str) -> Generator[GrpcApplication]:
    """Open a trusted Application channel for one call or stream; close it on errors and observer exit."""
    with _runner_channel(endpoint) as channel:
        yield GrpcApplication(channel, key=key)


class _ResumeHeader(BaseModel):
    generation: int = Field(strict=True, ge=0, lt=2**63)
    form_id: str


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
    """Dispatch an existing standalone approval to the configured runner. Never claim locally.

    The database supplies run ownership. The host verifies the original generation, checkpoint digest
    and committed form before rotating the attempt. Duplicate delivery cannot restart the graph.
    """
    header = _ResumeHeader.model_validate_json(checkpoint)
    if header.form_id not in form_ids:
        raise ValueError("Approval does not match the settled form")
    request = app.ResumeRunRequest(
        app_id=app_id,
        run_id=run_id,
        revision_id=revision_id,
        generation=header.generation,
        pause_id=pause_id,
        pause_type=PauseType.HITL_REQUIRED,
        actor=app.ActorContext(
            tenant_id=tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=end_user_id,
            user_from=UserFrom.END_USER,
            invoke_from=InvokeFrom.SERVICE_API,
        ),
    )
    with _runner_channel(endpoint) as channel:
        application = GrpcApplication(channel, key=key, timeout=5)
        # The first event confirms admission. The runner owns execution after the observer detaches.
        with closing(application.resume_run(request)) as events:
            if next(events).WhichOneof("event") != WorkflowEventName.WORKFLOW_STARTED:
                raise RuntimeError("Runner did not confirm approval resume")


@dataclass(frozen=True)
class LocalRuntime:
    """The worker owns this channel; node adapters cannot override its actor or task."""

    client: GrpcRuntimeClient
    identity: rt.RunIdentity
    run_id: str
    task_id: str

    def read_upload(self, file_id: str) -> bytes:
        """Read a persisted system upload. Denied or incomplete reads never fall back to local storage."""
        request = rt.ReadFileRequest(
            file_id=file_id, run_id=self.run_id, identity=self.identity, local_task_id=self.task_id
        )
        stream = self.client.compute.ReadFileStream(request, timeout=30)
        content = bytearray()
        try:
            for chunk in stream:
                if len(content) + len(chunk.data) > 32 << 20:
                    raise ValueError("Upload exceeds runtime limit")
                content.extend(chunk.data)
            return bytes(content)
        except grpc.RpcError as exc:
            raise RuntimeError("Runtime upload unavailable") from exc
        finally:
            stream.cancel()

    def invoke(self, call: rt.InvokeModelRequest) -> Iterator[rt.ModelChunk]:
        """Bind the prompt to this attempt. Never retry a partially delivered model response."""
        call.identity.CopyFrom(self.identity)
        call.run_id = self.run_id
        call.local_task_id = self.task_id
        stream = self.client.model.InvokeModelStream(call, timeout=90)
        try:
            yield from stream
        except grpc.RpcError as exc:
            raise RuntimeError("Runtime model invocation failed") from exc
        finally:
            stream.cancel()


model_runtime: ContextVar[LocalRuntime | None] = ContextVar("model_runtime", default=None)
upload_runtime: ContextVar[LocalRuntime | None] = ContextVar("upload_runtime", default=None)


@contextmanager
def bind_runtime(entity: WorkflowAppGenerateEntity, *, published: bool) -> Generator[None]:
    """Bind only published Service API end-user workflows. Close the channel on every worker exit."""
    enabled = (
        dify_config.APP_RUNTIME_MODEL_ENABLED
        and published
        and entity.invoke_from == InvokeFrom.SERVICE_API
        and entity.user_from == UserFrom.END_USER
        and entity.connection_context is None
    )
    runtime = None
    if enabled:
        config = entity.app_config
        identity = rt.RunIdentity(
            scope=rt.RuntimeScope(
                tenant_id=config.tenant_id,
                app_id=config.app_id,
                environment_id=DEFAULT_ENVIRONMENT_ID,
                revision_id=config.workflow_id,
            ),
            end_user_id=entity.user_id,
        )
        runtime = LocalRuntime(
            _client(dify_config.APP_RUNTIME_API_ENDPOINT or "", dify_config.INNER_API_KEY or ""),
            identity,
            entity.workflow_execution_id,
            entity.task_id,
        )
    token = model_runtime.set(runtime if dify_config.APP_RUNTIME_MODEL_ENABLED else None)
    file_token = upload_runtime.set(runtime if dify_config.APP_RUNTIME_MODEL_ENABLED else None)
    try:
        yield
    finally:
        model_runtime.reset(token)
        upload_runtime.reset(file_token)
        if runtime:
            runtime.client.close()


def verify_local_pause(
    *, endpoint: str, key: str, entity: WorkflowAppGenerateEntity, pause_id: str, graph: str, checkpoint: bytes
) -> bool:
    """Before a local claim, verify both snapshots. Return False for a stale owner; propagate all other failures."""
    config = entity.app_config
    if entity.user_from != UserFrom.END_USER or entity.invoke_from != InvokeFrom.SERVICE_API:
        raise ValueError("Invalid pause actor")
    request = rt.LoadResumeRequest(
        run_id=entity.workflow_execution_id,
        pause_id=pause_id,
        local_task_id=entity.task_id,
        identity=rt.RunIdentity(
            scope=rt.RuntimeScope(
                tenant_id=config.tenant_id,
                app_id=config.app_id,
                revision_id=config.workflow_id,
                environment_id=DEFAULT_ENVIRONMENT_ID,
            ),
            end_user_id=entity.user_id,
        ),
    )
    with closing(_client(endpoint, key)) as client:
        try:
            result = client.pause.LoadResumeContext(request, timeout=30)
        except grpc.RpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return False
            raise
    if (
        result.pause_id != pause_id
        or result.revision_id != config.workflow_id
        or result.graph_sha256 != hashlib.sha256(graph.encode()).digest()
        or result.checkpoint_sha256 != hashlib.sha256(checkpoint).digest()
    ):
        raise ValueError("Workflow pause snapshot mismatch")
    return True


def verify_publication(
    *, endpoint: str, key: str, tenant_id: str, app_id: str, revision_id: str, end_user_id: str, graph: str
) -> None:
    """Verify the selected snapshot before starting local execution. Never retry through another runner."""
    if not end_user_id:
        raise ValueError("Invalid runtime actor")
    request = rt.FetchRevisionBundleRequest(
        tenant_id=tenant_id,
        app_id=app_id,
        environment_id=DEFAULT_ENVIRONMENT_ID,
        revision_id=revision_id,
        verify_for_end_user_id=end_user_id,
    )
    data = bytearray()
    with closing(_client(endpoint, key)) as client:
        stream = client.revision.FetchRevisionBundle(request, timeout=5)
        for chunk in stream:
            if len(data) + len(chunk.data) > 4096:
                raise ValueError("Invalid revision verification response")
            data.extend(chunk.data)
    bundle = rt.RevisionBundle.FromString(bytes(data))
    if bundle.revision_id != revision_id or bundle.graph_sha256 != hashlib.sha256(graph.encode()).digest():
        raise ValueError("Workflow publication mismatch")
