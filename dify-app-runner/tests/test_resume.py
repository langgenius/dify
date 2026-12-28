import json
from pathlib import Path

import grpc
import pytest
import test_hosted
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from test_runner import AUTH, launch, workflow

hosted = test_hosted.hosted


def approval_bundle() -> bytes:
    # The published graph contains only the v2 node reference, not the host's form definition.
    nodes = [
        {"id": "input", "data": {"type": "start", "title": "Start", "variables": []}},
        {"id": "review", "data": {"type": "human-input", "title": "Review", "version": "2"}},
    ]
    edges = [{"source": "input", "target": "review"}]
    for handle, target in [("approve", "approved"), ("__timeout", "expired")]:
        outputs = [{"variable": "answer", "value_selector": ["review", "__action_id"]}]
        nodes.append({"id": target, "data": {"type": "end", "title": target, "outputs": outputs}})
        edges.append({"source": "review", "target": target, "sourceHandle": handle})
    dsl = json.dumps({"kind": "graph", "graph": {"nodes": nodes, "edges": edges}}).encode()
    return rt.RevisionBundle(revision_id="rev", dsl=dsl).SerializeToString()


@pytest.mark.parametrize("outcome", ["scheduled", "approve", "timeout"])
def test_handoff(hosted: test_hosted.Hosted, tmp_path: Path, outcome: str) -> None:
    host, _, first = hosted
    scheduled = outcome == "scheduled"
    host.message_id = ""
    request = test_hosted.published(outcome)
    request.allow_pause = True
    request.pause_before_start = scheduled
    if not scheduled:
        host.bundle = approval_bundle()
        request.inputs_json = b"{}"

    events = list(first.InvokeStream(request, metadata=AUTH, timeout=10))
    assert events[-1].HasField("workflow_paused"), events
    paused = events[-1].workflow_paused
    (pause,) = host.pauses
    assert pause.identity == host.starts[0].identity and pause.run_id == request.run_id
    assert pause.pause_type == ("scheduled_pause" if scheduled else "hitl_required")
    assert pause.node_id == ("" if scheduled else "review")
    assert pause.last_seq == events[-1].seq and pause.checkpoint and not host.finishes
    assert paused.pause_id and bool(paused.form_id) == (not scheduled)
    assert paused.total_steps == (0 if scheduled else 1)
    query = app.GetRunStatusRequest(app_id=request.app_id, run_id=request.run_id)
    status = first.GetRunStatus(query, metadata=AUTH, timeout=5)
    assert (status.state, status.last_seq) == (app.RUN_STATE_PAUSED, pause.last_seq)
    assert status.pause_reasons[0].pause_type == pause.pause_type
    assert json.loads(status.pause_reasons[0].payload_json)["pause_id"] == paused.pause_id
    if scheduled:
        assert [e.WhichOneof("event") for e in events] == ["workflow_started", "workflow_paused"]
        assert first.Invoke(workflow("slot-after-pause"), metadata=AUTH, timeout=10).status == "SUCCEEDED"
    elif outcome == "approve":
        host.form = rt.FormOutcome(content="Approve?", action_id="approve", action_title="Approve")
    else:
        host.form = rt.FormOutcome(content="Approve?", timeout_unix=1700000000)

    current = test_hosted.linear_graph({"input": {"type": "start"}, "output": {"type": "end", "outputs": []}})
    host.bundle = rt.RevisionBundle(revision_id="new", dsl=current).SerializeToString()
    resume = app.ResumeRunRequest(
        app_id=request.app_id,
        run_id=request.run_id,
        revision_id=request.revision_id,
        generation=request.generation,
        actor=request.actor,
        pause_type=pause.pause_type,
        pause_id=paused.pause_id,
    )
    directory = tmp_path / "b"
    directory.mkdir()
    with launch(directory, "--runtime-endpoint", host.target, "--runtime-ca", str(tmp_path / "cert.pem")) as (
        _,
        second,
    ):
        resumed = list(second.ResumeRun(resume, metadata=AUTH, timeout=10))
    assert len(host.fetches) == len(host.starts) == 1
    assert resumed[0].workflow_started.reason == "resumption", resumed
    assert [e.seq for e in resumed] == list(range(pause.last_seq + 1, pause.last_seq + 1 + len(resumed)))
    assert all(e.WhichOneof("event") == e.event_type and not e.payload_json for e in events + resumed)
    expected = {"answer": {"scheduled": "Ada", "approve": "approve", "timeout": ""}[outcome]}
    assert resumed[-1].workflow_finished.status == "succeeded", resumed
    assert json.loads(resumed[-1].workflow_finished.outputs_json) == expected
    (finish,) = host.finishes
    assert (finish.run_id, finish.status, json.loads(finish.outputs_json)) == (request.run_id, "SUCCEEDED", expected)
    assert finish.identity == rt.RunIdentity(
        scope=pause.identity.scope, end_user_id=pause.identity.end_user_id, attempt_id=host.attempts[paused.pause_id]
    )

    if scheduled:
        # A still has a paused session, so the host, not B's completed-session cache, rejects the stale claim.
        with pytest.raises(grpc.RpcError) as duplicate:
            list(first.ResumeRun(resume, metadata=AUTH, timeout=10))
        assert duplicate.value.code() == grpc.StatusCode.ALREADY_EXISTS
        assert [claim.pause_id for claim in host.claims] == [paused.pause_id] * 2
        assert first.Invoke(workflow("slot-after-rejection"), metadata=AUTH, timeout=10).status == "SUCCEEDED"
        assert len(host.finishes) == 1
    else:
        (review,) = [e.node_started for e in events if e.node_started.node_id == "review"]
        assert review.id and any(e.node_started.id == review.id for e in resumed)
        assert [row.index for batch in host.batches for row in batch.executions] == [1, 2, 3]
        assert [e.node_started.index for e in resumed if e.HasField("node_started")] == [2, 3]
        assert resumed[-1].workflow_finished.total_steps == 3
        assert [e.node_finished.node_id for e in resumed if e.HasField("node_finished")] == [
            "review",
            "approved" if outcome == "approve" else "expired",
        ]
        if outcome == "approve":
            (filled,) = [e.human_input_form_filled for e in resumed if e.HasField("human_input_form_filled")]
            assert filled.form_id == paused.form_id
            assert (filled.action_id, filled.action_text, filled.rendered_content) == ("approve", "Approve", "Approve?")
        else:
            (timeout,) = [e.human_input_form_timeout for e in resumed if e.HasField("human_input_form_timeout")]
            assert timeout.form_id == paused.form_id
            assert timeout.expiration_time == host.form.timeout_unix


def test_stop_before_pause(hosted: test_hosted.Hosted) -> None:
    host, _, stub = hosted
    host.message_id = ""
    request = test_hosted.published("stop-before-pause")
    request.allow_pause = request.pause_before_start = True
    request.files.add(file_id="upload")
    assert stub.Start(request, metadata=AUTH, timeout=10).accepted
    assert host.blocked.wait(4)
    try:
        stop = app.StopRequest(app_id=request.app_id, run_id=request.run_id)
        assert stub.Stop(stop, metadata=AUTH, timeout=5).accepted
    finally:
        host.release.set()
    attach = app.AttachStreamRequest(app_id=request.app_id, run_id=request.run_id)
    events = list(stub.AttachEventStream(attach, metadata=AUTH, timeout=10))
    assert events[-1].workflow_finished.status == "stopped", events
    assert not host.pauses
    (finish,) = host.finishes
    assert (finish.run_id, finish.status) == (request.run_id, "STOPPED")
