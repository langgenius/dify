"""Exercise generated stubs against local fixtures without a runner or host."""

from concurrent.futures import ThreadPoolExecutor

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1 import application_pb2_grpc as application
from dify_app_proto.routing.v1 import routing_pb2 as routing
from dify_app_proto.routing.v1 import routing_pb2_grpc as routing_rpc
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as runtime


class Endpoint(application.ApplicationServiceServicer):
    def Start(self, request, context):
        return app.StartResponse(run_id=request.run_id, accepted=True)

    def InvokeStream(self, request, context):
        yield app.ApplicationEvent(
            run_id=request.run_id, seq=1, text_chunk=app.TextEvent(text="你好")
        )
        yield app.ApplicationEvent(
            run_id=request.run_id,
            seq=2,
            workflow_finished=app.WorkflowFinished(status="succeeded", total_tokens=0),
        )


class Host(runtime.ToolAndComputeServiceServicer, runtime.ExecutionStateServiceServicer):
    def FinishRun(self, request, context):
        meta = dict(context.invocation_metadata())
        assert meta.get("x-inner-api-key") == "test-inner-key"
        assert request.exceptions_count == 2
        return rt.FinishRunResponse()

    def WriteToolFileStream(self, request_iterator, context):
        header = next(request_iterator).header
        size = sum(len(chunk.data) for chunk in request_iterator)
        return rt.StoredFile(name=header.name, size_bytes=size)


class ControlPlane(
    routing_rpc.SchedulerServiceServicer,
    routing_rpc.RouterServiceServicer,
    routing_rpc.RouteSinkServiceServicer,
):
    def __init__(self) -> None:
        self._routes: dict[str, routing.RunRoute] = {}

    def EnsureReady(self, request, context):
        return routing.EnsureReadyResponse(
            target=routing.RunnerEndpoint(
                runner_id="local",
                endpoint="127.0.0.1:50051",
                runner_epoch=7,
                serving=True,
            )
        )

    def ResolveRun(self, request, context):
        route = self._routes.get(request.run_id)
        return routing.ResolveRunResponse(found=route is not None, route=route)

    def UpsertRunRoute(self, request, context):
        self._routes[request.route.run_id] = request.route
        return routing.UpsertRunRouteResponse(applied=True)


with ThreadPoolExecutor(max_workers=2) as pool:
    server = grpc.server(pool)
    control = ControlPlane()
    host_servicer = Host()
    application.add_ApplicationServiceServicer_to_server(Endpoint(), server)
    runtime.add_ToolAndComputeServiceServicer_to_server(host_servicer, server)
    runtime.add_ExecutionStateServiceServicer_to_server(host_servicer, server)
    routing_rpc.add_SchedulerServiceServicer_to_server(control, server)
    routing_rpc.add_RouterServiceServicer_to_server(control, server)
    routing_rpc.add_RouteSinkServiceServicer_to_server(control, server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
            client = application.ApplicationServiceStub(channel)
            request = app.InvokeRequest(run_id="example")
            assert client.Start(request, timeout=5) == app.StartResponse(
                run_id="example", accepted=True
            )
            first, last = client.InvokeStream(request, timeout=5)
            assert (first.seq, last.seq) == (1, 2)
            assert (
                first.WhichOneof("event") == "text_chunk"
                and first.text_chunk.text == "你好"
            )
            assert last.workflow_finished.HasField("total_tokens")
            assert not last.workflow_finished.HasField("total_steps")
            upload = runtime.ToolAndComputeServiceStub(channel).WriteToolFileStream
            chunks = [
                rt.WriteToolFileChunk(header=rt.ToolFileHeader(name="sample")),
                rt.WriteToolFileChunk(data=b"\xff\x00"),
                rt.WriteToolFileChunk(data=b"abc"),
            ]
            assert upload(iter(chunks), timeout=5) == rt.StoredFile(
                name="sample", size_bytes=5
            )
            scheduler = routing_rpc.SchedulerServiceStub(channel)
            router = routing_rpc.RouterServiceStub(channel)
            sink = routing_rpc.RouteSinkServiceStub(channel)
            ready = scheduler.EnsureReady(
                routing.EnsureReadyRequest(
                    scope=routing.RoutingScope(
                        tenant_id="tenant",
                        environment_id="default",
                        app_id="app",
                        revision_id="rev",
                    ),
                    run_id="example",
                ),
                timeout=5,
            )
            assert ready.target.serving and ready.target.runner_epoch == 7
            route = routing.RunRoute(
                run_id="example",
                tenant_id="tenant",
                app_id="app",
                revision_id="rev",
                task_id="task-1",
                backend=routing.BACKEND_KIND_STANDALONE,
                target=ready.target,
            )
            assert sink.UpsertRunRoute(
                routing.UpsertRunRouteRequest(route=route), timeout=5
            ).applied
            resolved = router.ResolveRun(
                routing.ResolveRunRequest(
                    tenant_id="tenant", app_id="app", run_id="example"
                ),
                timeout=5,
            )
            assert resolved.found and resolved.route == route
        rt_client = GrpcRuntimeClient(f"127.0.0.1:{port}", None, "test-inner-key")
        try:
            rt_client.state.FinishRun(
                rt.FinishRunRequest(run_id="example", status="PARTIAL_SUCCEEDED", exceptions_count=2),
                timeout=5,
            )
            assert rt_client.compute.WriteToolFileStream(
                iter(
                    [
                        rt.WriteToolFileChunk(header=rt.ToolFileHeader(name="via-client")),
                        rt.WriteToolFileChunk(data=b"hello"),
                    ]
                ),
                timeout=5,
            ) == rt.StoredFile(name="via-client", size_bytes=5)
        finally:
            rt_client.close()
    finally:
        server.stop(0).wait()
