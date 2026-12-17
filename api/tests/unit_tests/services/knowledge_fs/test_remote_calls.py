"""Forwarding a granted operation: the request it builds and what it refuses to build."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
from pydantic import JsonValue

from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError, KnowledgeFSProductRequestRejectedError
from services.knowledge_fs.operation_specs import (
    KNOWLEDGE_FS_OPERATION_SPECS,
    KnowledgeFSResourceKind,
    KnowledgeFSTransport,
)
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.product_remote import (
    KnowledgeFSRemoteBinaryRequest,
    KnowledgeFSRemoteMultipartFile,
    KnowledgeFSRemoteMultipartRequest,
)
from services.knowledge_fs.remote_calls import (
    KnowledgeFSFileRemoteCalls,
    KnowledgeFSRemoteCalls,
    compact_body,
    compact_query,
    filled_query,
    json_object,
    path_segment,
    resolve_product_path,
)
from services.knowledge_fs.space_access.contracts import SpaceGrant
from tests.helpers.unit.knowledge_fs_console import RecordingRemote


def _grant(operation: KnowledgeFSOperation) -> SpaceGrant:
    return SpaceGrant(
        operation=operation,
        workspace_id="ws-1",
        knowledge_space_id="ks-1",
        knowledge_space_revision=9,
        capability_token="capability-token",
        trace_id="trace-1",
        expires_at=datetime(2030, 1, 1, tzinfo=UTC),
    )


def test_a_json_call_binds_the_space_and_path_parameters_and_carries_the_grant() -> None:
    remote = RecordingRemote(reply={"ok": True})
    calls = KnowledgeFSRemoteCalls(load_remote=lambda: remote)

    reply = calls.json(
        grant=_grant(KnowledgeFSOperation.ACT_ON_TIDY_FINDING),
        payload={"action": "dismiss"},
        query=(("a", "1"),),
        path_parameters=(("findingId", "f" * 64),),
    )

    assert reply == {"ok": True}
    assert remote.requests == [
        {
            "operation_id": "actOnTidyFinding",
            "method": "POST",
            "path": f"/knowledge-spaces/ks-1/tidy/findings/{'f' * 64}/actions",
            "namespace_id": "ws-1",
            "knowledge_space_id": "ks-1",
            "capability_token": "capability-token",
            "trace_id": "trace-1",
            "payload": {"action": "dismiss"},
            "query": [["a", "1"]],
            "headers": [],
        }
    ]


def test_an_operation_with_another_transport_is_not_sent_as_json() -> None:
    remote = RecordingRemote()
    calls = KnowledgeFSRemoteCalls(load_remote=lambda: remote)
    streamed = next(
        operation
        for operation in KnowledgeFSOperation
        if KNOWLEDGE_FS_OPERATION_SPECS[operation].transport is KnowledgeFSTransport.SSE
    )

    with pytest.raises(KnowledgeFSOperationUnavailableError, match="buffered JSON"):
        calls.json(grant=_grant(streamed))

    assert remote.requests == []


def test_an_unbound_path_parameter_is_refused_before_anything_is_sent() -> None:
    remote = RecordingRemote()
    calls = KnowledgeFSRemoteCalls(load_remote=lambda: remote)

    with pytest.raises(KnowledgeFSOperationUnavailableError, match="path resolver"):
        calls.json(grant=_grant(KnowledgeFSOperation.ACT_ON_TIDY_FINDING))

    assert remote.requests == []


@pytest.mark.parametrize("segment", ["", " a", "a/b", "..", ".", "a%2f", "a?b", "a#b", "a\\b", "a\nb", "x" * 1_001])
def test_a_path_segment_that_could_change_the_route_is_rejected_as_a_bad_request(segment: str) -> None:
    with pytest.raises(KnowledgeFSProductRequestRejectedError) as rejected:
        path_segment(segment)

    assert rejected.value.status_code == 400


def test_a_child_resource_path_needs_its_resource_id() -> None:
    assert (
        resolve_product_path(
            template="/documents/{id}",
            knowledge_space_id="ks-1",
            resource_id="doc-1",
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            path_parameters=(),
        )
        == "/documents/doc-1"
    )
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="child resource"):
        resolve_product_path(
            template="/documents/{id}",
            knowledge_space_id="ks-1",
            resource_id=None,
            resource_resolver=KnowledgeFSResourceKind.DOCUMENT,
            path_parameters=(),
        )


def test_a_call_on_a_query_names_the_space_last_in_the_query_and_carries_its_headers() -> None:
    remote = RecordingRemote(reply={})
    calls = KnowledgeFSRemoteCalls(load_remote=lambda: remote)

    calls.json(
        grant=_grant(KnowledgeFSOperation.LIST_TRACE_EVIDENCE),
        query=(("limit", "25"),),
        path_parameters=(("traceId", "trace-9"),),
        idempotency_key="key-00001",
    )

    assert remote.requests[0]["path"] == "/queries/trace-9/evidence"
    assert remote.requests[0]["query"] == [["limit", "25"], ["knowledgeSpaceId", "ks-1"]]
    assert remote.requests[0]["headers"] == [["Idempotency-Key", "key-00001"]]


def test_a_call_addressed_under_the_space_does_not_repeat_it_in_the_query() -> None:
    remote = RecordingRemote(reply={})
    calls = KnowledgeFSRemoteCalls(load_remote=lambda: remote)

    calls.json(grant=_grant(KnowledgeFSOperation.LIST_TRACES), query=(("cursor", "c"),))

    assert remote.requests[0]["path"] == "/knowledge-spaces/ks-1/quality/traces"
    assert remote.requests[0]["query"] == [["cursor", "c"]]


@dataclass
class _FileRemote:
    requests: list[KnowledgeFSRemoteMultipartRequest | KnowledgeFSRemoteBinaryRequest] = field(default_factory=list)

    def execute_multipart(self, request: KnowledgeFSRemoteMultipartRequest) -> JsonValue:
        self.requests.append(request)
        return {"multipart": True}

    def execute_binary(self, request: KnowledgeFSRemoteBinaryRequest) -> JsonValue:
        self.requests.append(request)
        return {"binary": True}


def test_a_multipart_call_sends_the_file_to_the_space_under_the_grant() -> None:
    remote = _FileRemote()
    file = KnowledgeFSRemoteMultipartFile(filename="guide.pdf", content_type="application/pdf", body=b"pdf")

    reply = KnowledgeFSFileRemoteCalls(load_remote=lambda: remote).multipart(
        grant=_grant(KnowledgeFSOperation.CREATE_DOCUMENT), file=file
    )

    assert reply == {"multipart": True}
    assert remote.requests == [
        KnowledgeFSRemoteMultipartRequest(
            operation_id=KnowledgeFSOperation.CREATE_DOCUMENT,
            method="POST",
            path="/knowledge-spaces/ks-1/documents",
            namespace_id="ws-1",
            knowledge_space_id="ks-1",
            capability_token="capability-token",
            trace_id="trace-1",
            file=file,
        )
    ]


def test_a_binary_call_names_the_space_in_the_query() -> None:
    remote = _FileRemote()

    reply = KnowledgeFSFileRemoteCalls(load_remote=lambda: remote).binary(
        grant=_grant(KnowledgeFSOperation.UPLOAD_SMALL_FILE), resource_id="session-1", body=b"bytes"
    )

    assert reply == {"binary": True}
    assert remote.requests == [
        KnowledgeFSRemoteBinaryRequest(
            operation_id=KnowledgeFSOperation.UPLOAD_SMALL_FILE,
            method="POST",
            path="/upload-sessions/session-1/small-file",
            namespace_id="ws-1",
            knowledge_space_id="ks-1",
            capability_token="capability-token",
            trace_id="trace-1",
            body=b"bytes",
            query=(("knowledgeSpaceId", "ks-1"),),
        )
    ]


def test_a_file_call_refuses_an_operation_of_another_transport() -> None:
    remote = _FileRemote()
    calls = KnowledgeFSFileRemoteCalls(load_remote=lambda: remote)
    file = KnowledgeFSRemoteMultipartFile(filename="a", content_type="text/plain", body=b"a")

    with pytest.raises(KnowledgeFSOperationUnavailableError, match="multipart"):
        calls.multipart(grant=_grant(KnowledgeFSOperation.UPLOAD_SMALL_FILE), file=file)
    with pytest.raises(KnowledgeFSOperationUnavailableError, match="binary"):
        calls.binary(grant=_grant(KnowledgeFSOperation.CREATE_DOCUMENT), resource_id="s", body=b"a")

    assert remote.requests == []


def test_compact_body_and_query_leave_out_unset_values_in_order() -> None:
    assert compact_body(("b", 1), ("a", None), ("c", False)) == {"b": 1, "c": False}
    assert compact_query(("limit", 25), ("cursor", None), ("q", "")) == (("limit", "25"), ("q", ""))


def test_filled_query_also_leaves_out_empty_values() -> None:
    assert filled_query(("cursor", ""), ("q", "x"), ("status", None)) == (("q", "x"),)


def test_json_object_dumps_a_mapping_and_keeps_none() -> None:
    assert json_object(None) is None
    assert json_object({"a": (1, 2)}) == {"a": [1, 2]}
