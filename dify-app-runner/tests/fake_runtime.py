import hashlib
import subprocess
from collections.abc import Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as rpc


def authenticate(context: grpc.ServicerContext) -> None:
    if dict(context.invocation_metadata()).get("x-inner-api-key") != "test-key":
        context.abort(grpc.StatusCode.UNAUTHENTICATED, "invalid key")


class FakeRuntimeServer(
    rpc.RuntimeDiscoveryServiceServicer, rpc.RevisionServiceServicer, rpc.ExecutionStateServiceServicer
):
    def __init__(self, dsl: bytes) -> None:
        self.bundle = rt.RevisionBundle(revision_id="rev", dsl=dsl).SerializeToString()
        self.fetches: list[rt.FetchRevisionBundleRequest] = []
        self.starts: list[rt.StartRunRequest] = []
        self.batches: list[rt.BatchSaveNodeExecutionsRequest] = []
        self.finishes: list[rt.FinishRunRequest] = []
        self.blocked = Event()
        self.release = Event()

    def Describe(self, request: rt.DescribeRuntimeRequest, context: grpc.ServicerContext) -> rt.RuntimeDescriptor:
        authenticate(context)
        return rt.RuntimeDescriptor(
            protocol_version="dify.runtime.v1", supported_services=["revision", "execution_state"]
        )

    def FetchRevisionBundle(
        self, request: rt.FetchRevisionBundleRequest, context: grpc.ServicerContext
    ) -> Iterator[rt.BundleChunk]:
        authenticate(context)
        self.fetches.append(request)
        yield rt.BundleChunk(data=self.bundle[:3])
        yield rt.BundleChunk(data=self.bundle[3:])

    def StartRun(self, request: rt.StartRunRequest, context: grpc.ServicerContext) -> rt.StartRunContext:
        authenticate(context)
        self.starts.append(request)
        if request.run_id == "denied":
            context.abort(grpc.StatusCode.ALREADY_EXISTS, "duplicate run")
        return rt.StartRunContext(
            authorized_scope=request.identity.scope,
            task_id="task",
            conversation_id="chat",
            message_id="msg",
            bundle_sha256=b"wrong" if request.run_id == "tampered" else hashlib.sha256(self.bundle).digest(),
            persist_node_executions=request.run_id != "no-save",
        )

    def BatchSaveNodeExecutions(
        self, request: rt.BatchSaveNodeExecutionsRequest, context: grpc.ServicerContext
    ) -> rt.Empty:
        authenticate(context)
        self.batches.append(request)
        if request.run_id in {"stop", "kill"}:
            self.blocked.set()
            self.release.wait(8)
        return rt.Empty()

    def FinishRun(self, request: rt.FinishRunRequest, context: grpc.ServicerContext) -> rt.Empty:
        authenticate(context)
        self.finishes.append(request)
        if request.run_id == "committed":
            self.blocked.set()
            self.release.wait(8)
        return rt.Empty()

    @contextmanager
    def serve(self, path: Path) -> Generator[tuple[str, Path]]:
        cert, key = path / "cert.pem", path / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            check=True,
            capture_output=True,
        )
        credentials = grpc.ssl_server_credentials([(key.read_bytes(), cert.read_bytes())])
        with ThreadPoolExecutor(max_workers=4) as pool:
            server = grpc.server(pool)
            rpc.add_RuntimeDiscoveryServiceServicer_to_server(self, server)
            rpc.add_RevisionServiceServicer_to_server(self, server)
            rpc.add_ExecutionStateServiceServicer_to_server(self, server)
            port = server.add_secure_port("127.0.0.1:0", credentials)
            server.start()
            try:
                yield f"127.0.0.1:{port}", cert
            finally:
                self.release.set()
                server.stop(0).wait()
