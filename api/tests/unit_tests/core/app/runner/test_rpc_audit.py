import json
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import NoReturn, override

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1 import application_pb2_grpc as application
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as runtime
from sqlalchemy import create_engine

from adapters.app_runner import audit
from adapters.app_runner.grpc_client import GrpcApplication
from configs import dify_config

RUN = "11111111-1111-1111-1111-111111111111"


def test_sampling_matches_runner_and_rejects_non_uuid(monkeypatch: pytest.MonkeyPatch) -> None:
    for percent, expected in [(0, False), (32, False), (33, True), (100, True)]:
        monkeypatch.setattr(dify_config, "APP_RUNNER_AUDIT_PERCENT", percent)
        assert audit.sampled(RUN) is expected
        assert not audit.sampled("private" * 5 + "!")


class _Service(application.ApplicationServiceServicer, runtime.ExecutionStateServiceServicer):
    @override
    def InvokeStream(self, request: app.InvokeRequest, context: grpc.ServicerContext) -> Iterator[app.ApplicationEvent]:
        assert context.is_active()
        for kind in ("workflow_started", "workflow_finished"):
            yield app.ApplicationEvent(
                run_id=request.run_id, task_id=RUN, event_type=kind, payload_json=b"private event"
            )

    @override
    def AttachEventStream(self, request: app.AttachStreamRequest, context: grpc.ServicerContext) -> NoReturn:
        assert request.run_id == RUN
        context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, "private deadline")

    @override
    def StartRun(self, request: rt.StartRunRequest, context: grpc.ServicerContext) -> rt.StartRunContext:
        if request.query:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "private error")
        engine = create_engine("sqlite://")
        audit.observe_sql(engine)
        audit.observe_sql(engine)
        with engine.connect() as conn:
            conn.exec_driver_sql("select 'private sql'")
        engine.dispose()
        return rt.StartRunContext(task_id=RUN)


def test_sampled_stream_and_host_do_not_expose_payloads(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(dify_config, "APP_RUNNER_AUDIT_PERCENT", 100)
    caplog.set_level(logging.INFO, logger=audit.__name__)
    with ThreadPoolExecutor(max_workers=2) as workers:
        server = grpc.server(workers, interceptors=[audit.HostAudit()])
        # Generated stubs mark unused methods abstract; grpc supplies UNIMPLEMENTED handlers at runtime.
        service = _Service()  # type: ignore[bad-instantiation]
        application.add_ApplicationServiceServicer_to_server(service, server)
        runtime.add_ExecutionStateServiceServicer_to_server(service, server)
        port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        try:
            with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
                client = GrpcApplication(channel, key="private-key", timeout=5)
                req = app.InvokeRequest(run_id=RUN, query="private query")
                assert [e.event_type for e in client.invoke_stream(req)] == ["workflow_started", "workflow_finished"]
                assert list(client.observe_job(req, 5)) == []
                host = runtime.ExecutionStateServiceStub(channel)
                assert host.StartRun(rt.StartRunRequest(run_id=RUN), timeout=5).task_id == RUN
                with pytest.raises(grpc.RpcError) as error:
                    host.StartRun(rt.StartRunRequest(run_id=RUN, query="private query"), timeout=5)
                assert error.value.code() == grpc.StatusCode.INVALID_ARGUMENT
        finally:
            server.stop(0).wait()
    logs = [r.getMessage() for r in caplog.records if r.name == audit.__name__]
    assert "private" not in "".join(logs)
    live, attached, success, failure = map(json.loads, logs)
    assert live["method"] == "InvokeStream"
    assert live["count"] == 2
    assert live["first_ms"] <= live["terminal_ms"] <= live["duration_ms"]
    assert attached["method"] == "AttachEventStream"
    assert attached["status"] == "DEADLINE_EXCEEDED"
    assert success["attempt"] == RUN
    assert success["sql_count"] == 1
    assert failure["status"] == "INVALID_ARGUMENT"
    assert "sql_count" not in failure
