"""Exercise generated stubs against local fixtures without a runner or host."""

from concurrent.futures import ThreadPoolExecutor

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1 import application_pb2_grpc as application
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


class Host(runtime.ToolAndComputeServiceServicer):
    def WriteToolFileStream(self, request_iterator, context):
        header = next(request_iterator).header
        size = sum(len(chunk.data) for chunk in request_iterator)
        return rt.StoredFile(name=header.name, size_bytes=size)


with ThreadPoolExecutor(max_workers=2) as pool:
    server = grpc.server(pool)
    application.add_ApplicationServiceServicer_to_server(Endpoint(), server)
    runtime.add_ToolAndComputeServiceServicer_to_server(Host(), server)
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
    finally:
        server.stop(0).wait()
