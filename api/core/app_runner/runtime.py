"""Scoped RuntimeInterface callbacks for the in-process workflow runner."""

import hashlib
from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from urllib.parse import urlsplit

import grpc
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_app_proto.runtime.v1 import runtime_pb2 as rt

from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom, WorkflowAppGenerateEntity


def _client(endpoint: str, key: str) -> GrpcRuntimeClient:
    """Open an authenticated channel to the configured host. Non-loopback connections require TLS."""
    address = urlsplit("//" + endpoint)
    if not address.hostname or not address.port or address.netloc != endpoint or "@" in endpoint:
        raise ValueError("Invalid runtime endpoint")
    credentials = (
        grpc.local_channel_credentials() if address.hostname == "127.0.0.1" else grpc.ssl_channel_credentials()
    )
    return GrpcRuntimeClient(endpoint, credentials, key)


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
        (dify_config.APP_RUNTIME_MODEL_ENABLED or dify_config.APP_RUNTIME_UPLOADS_ENABLED)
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
                environment_id="default",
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
    file_token = upload_runtime.set(runtime if dify_config.APP_RUNTIME_UPLOADS_ENABLED else None)
    try:
        yield
    finally:
        model_runtime.reset(token)
        upload_runtime.reset(file_token)
        if runtime:
            runtime.client.close()


def verify_publication(
    *, endpoint: str, key: str, tenant_id: str, app_id: str, revision_id: str, end_user_id: str, graph: str
) -> None:
    """Verify the selected snapshot before starting local execution. Never retry through another runner."""
    if not end_user_id:
        raise ValueError("Invalid runtime actor")
    request = rt.FetchRevisionBundleRequest(
        tenant_id=tenant_id,
        app_id=app_id,
        environment_id="default",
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
