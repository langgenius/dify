import hashlib
import json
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
    rpc.RuntimeDiscoveryServiceServicer,
    rpc.RevisionServiceServicer,
    rpc.ExecutionStateServiceServicer,
    rpc.ModelServiceServicer,
    rpc.KnowledgeServiceServicer,
    rpc.ToolAndComputeServiceServicer,
):
    def __init__(self, dsl: bytes) -> None:
        self.bundle = rt.RevisionBundle(revision_id="rev", dsl=dsl).SerializeToString()
        self.fetches: list[rt.FetchRevisionBundleRequest] = []
        self.starts: list[rt.StartRunRequest] = []
        self.batches: list[rt.BatchSaveNodeExecutionsRequest] = []
        self.finishes: list[rt.FinishRunRequest] = []
        self.message_id = "msg"
        self.files = rt.RunFileContext()
        self.authorizations: list[rt.AuthorizeFilesRequest] = []
        self.reads: list[rt.ReadFileRequest] = []
        self.queries: list[rt.KnowledgeQuery] = []
        self.models: list[rt.InvokeModelRequest] = []
        self.tools: list[rt.InvokeToolRequest] = []
        self.tool_path: tuple[str, ...] = ()
        self.max_depth = 2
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
            message_id=self.message_id,
            files=self.files,
            bundle_sha256=b"wrong" if request.run_id == "tampered" else hashlib.sha256(self.bundle).digest(),
            persist_node_executions=request.run_id != "no-save",
            workflow_call_max_depth=self.max_depth,
            persist_workflow_tool_nodes=True,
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

    def RetrieveKnowledge(self, request: rt.KnowledgeQuery, context: grpc.ServicerContext) -> rt.KnowledgeResult:
        authenticate(context)
        self.queries.append(request)
        return rt.KnowledgeResult(records=[rt.KnowledgeRecord(content="private context", score=0.9)])

    def InvokeModelStream(
        self, request: rt.InvokeModelRequest, context: grpc.ServicerContext
    ) -> Iterator[rt.ModelChunk]:
        authenticate(context)
        self.models.append(request)
        for text in ("<thi", "nk>plan</think>he", "llo"):
            yield rt.ModelChunk(delta_json=json.dumps({"text": text}).encode())
        yield rt.ModelChunk(usage_json=b'{"total_tokens":17}')

    def InvokeTool(self, request: rt.InvokeToolRequest, context: grpc.ServicerContext) -> Iterator[rt.ToolEvent]:
        authenticate(context)
        if tuple(request.workflow_tool_path) != self.tool_path:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "unexpected workflow tool path")
        self.tools.append(request)
        if request.run_id == "stop-nested":
            context.add_callback(self.release.set)
            self.blocked.set()
            self.release.wait(8)
            return
        yield rt.ToolEvent(event_type="text", text="echo: ")
        yield rt.ToolEvent(event_type="text", text=json.loads(request.parameters_json)["value"])

    def ExecuteSandboxCode(
        self, request: rt.ExecuteCodeRequest, context: grpc.ServicerContext
    ) -> rt.ExecuteCodeResponse:
        authenticate(context)
        if request.code != "upper":
            context.abort(grpc.StatusCode.UNIMPLEMENTED, "unsupported code")
        return rt.ExecuteCodeResponse(
            outputs_json=json.dumps({"out": json.loads(request.inputs_json)["x"].upper()}).encode()
        )

    def RenderSandboxTemplate(
        self, request: rt.RenderTemplateRequest, context: grpc.ServicerContext
    ) -> rt.RenderTemplateResponse:
        authenticate(context)
        return rt.RenderTemplateResponse(output=request.template.replace("{{x}}", json.loads(request.inputs_json)["x"]))

    def HttpProxyRequest(self, request: rt.HttpProxyReq, context: grpc.ServicerContext) -> rt.HttpProxyResp:
        authenticate(context)
        return rt.HttpProxyResp(status_code=200, body=f"{request.method} {request.url}".encode())

    def AuthorizeFiles(self, request: rt.AuthorizeFilesRequest, context: grpc.ServicerContext) -> rt.RunFileContext:
        authenticate(context)
        self.authorizations.append(request)
        if request.file_ids != ["upload"]:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "unknown file")
        return rt.RunFileContext(grants=[rt.FileGrant(file_id="upload", size_bytes=5)])

    def ReadFileStream(self, request: rt.ReadFileRequest, context: grpc.ServicerContext) -> Iterator[rt.FileChunk]:
        authenticate(context)
        self.reads.append(request)
        yield rt.FileChunk(data=b"he")
        if request.run_id != "truncated":
            yield rt.FileChunk(data=b"llo")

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
            rpc.add_ModelServiceServicer_to_server(self, server)
            rpc.add_KnowledgeServiceServicer_to_server(self, server)
            rpc.add_ToolAndComputeServiceServicer_to_server(self, server)
            port = server.add_secure_port("127.0.0.1:0", credentials)
            server.start()
            try:
                yield f"127.0.0.1:{port}", cert
            finally:
                self.release.set()
                server.stop(0).wait()
