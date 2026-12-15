import json
from collections.abc import Generator
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from core.workflow.file_reference import build_file_reference
from repositories.file import reference_queries
from repositories.workflow import upload_file_references
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.entities.upload_file import UploadFileReferenceCandidate
from services.errors.file import UploadFileReferenceNotFoundError
from tests.helpers.unit.model_factories import make_upload_file


def _local_file(file_id: str) -> dict[str, str]:
    return {
        "transfer_method": "local_file",
        "reference": build_file_reference(record_id=file_id),
    }


def test_expired_session_aborts_workflow_reference_scan(sqlite_session: Session) -> None:
    """An expired claim must not treat an unfinished scan as evidence that files are unused."""
    reference_queries.FileReclamationContext("tenant", "task-1", float("-inf")).bind(sqlite_session)
    with pytest.raises(TimeoutError):
        upload_file_references.get_referenced_upload_file_ids(
            sqlite_session, tenant_id="tenant", candidates=[UploadFileReferenceCandidate("file", "key")]
        )


def test_deadline_during_opaque_read_closes_stream_and_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """If one chunk consumes the budget, close both generators without requesting another chunk or key."""
    now = 0.0
    closed: list[str] = []

    def keys() -> Generator[str]:
        """Yield one key and record closure before any further storage access."""
        try:
            yield "first"
            pytest.fail("requested another object after timeout")
        finally:
            closed.append("keys")

    def load_stream(key: str) -> Generator[bytes]:
        """Advance the clock as the first read finishes and track stream closure."""
        nonlocal now
        try:
            now = 1.0
            yield b"{}"
            pytest.fail("requested another chunk after timeout")
        finally:
            closed.append(key)

    monkeypatch.setattr(reference_queries, "monotonic", lambda: now)
    monkeypatch.setattr(upload_file_references.storage, "load_stream", load_stream)
    with pytest.raises(TimeoutError):
        upload_file_references._candidate_ids_maybe_referenced_by_opaque_payloads(
            keys(), tenant_id="tenant", candidates=[UploadFileReferenceCandidate("file", "key")], deadline=1.0
        )
    assert closed == ["first", "keys"]


def test_lock_new_workflow_references_validates_only_introduced_files(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    existing_file_id = str(uuid4())
    introduced_file_id = str(uuid4())
    sqlite_session.add_all(
        [
            make_upload_file(file_id=existing_file_id, tenant_id=tenant_id),
            make_upload_file(file_id=introduced_file_id, tenant_id=tenant_id),
        ]
    )
    sqlite_session.commit()

    lock_new_workflow_upload_file_references(
        sqlite_session,
        tenant_id=tenant_id,
        previous_payloads=({"files": [_local_file(existing_file_id)]},),
        current_payloads=({"files": [_local_file(existing_file_id), _local_file(introduced_file_id)]},),
    )


def test_unchanged_historical_missing_reference_does_not_block_update(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    missing_file = _local_file(str(uuid4()))

    lock_new_workflow_upload_file_references(
        sqlite_session,
        tenant_id=tenant_id,
        previous_payloads=({"file": missing_file, "status": "running"},),
        current_payloads=({"file": missing_file, "status": "succeeded"},),
    )


def test_new_missing_workflow_reference_is_rejected(sqlite_session: Session) -> None:
    with pytest.raises(UploadFileReferenceNotFoundError):
        lock_new_workflow_upload_file_references(
            sqlite_session,
            tenant_id=str(uuid4()),
            current_payloads=({"file": _local_file(str(uuid4()))},),
        )


def test_direct_attachment_is_required_even_when_the_graph_links_to_the_same_file(sqlite_session: Session) -> None:
    file_id = str(uuid4())
    with pytest.raises(UploadFileReferenceNotFoundError):
        lock_new_workflow_upload_file_references(
            sqlite_session,
            tenant_id=str(uuid4()),
            current_payloads=(f"![cover](/files/{file_id}/image-preview)",),
            direct_upload_file_ids=[file_id],
        )


@pytest.mark.parametrize("previously_linked", [False, True])
def test_structured_conversation_attachment_is_required_despite_graph_link(
    sqlite_session: Session, previously_linked: bool
) -> None:
    file_id = str(uuid4())
    graph = json.dumps({"notes": f"![preview](/files/{file_id}/image-preview)"})
    variables = json.dumps([{"value": _local_file(file_id)}])
    with pytest.raises(UploadFileReferenceNotFoundError):
        lock_new_workflow_upload_file_references(
            sqlite_session,
            tenant_id=str(uuid4()),
            previous_payloads=(graph,) if previously_linked else (),
            current_payloads=(graph, variables),
        )


def test_nested_serialized_local_reference_is_rejected(sqlite_session: Session) -> None:
    nested_state = json.dumps({"file": _local_file(str(uuid4()))})

    with pytest.raises(UploadFileReferenceNotFoundError):
        lock_new_workflow_upload_file_references(
            sqlite_session,
            tenant_id=str(uuid4()),
            current_payloads=({"serialized_graph_runtime_state": nested_state},),
        )


def test_nested_serialized_tool_file_is_not_treated_as_upload(sqlite_session: Session) -> None:
    nested_state = json.dumps(
        {
            "file": {
                "transfer_method": "tool_file",
                "reference": build_file_reference(record_id=str(uuid4())),
            }
        }
    )

    lock_new_workflow_upload_file_references(
        sqlite_session,
        tenant_id=str(uuid4()),
        current_payloads=({"serialized_graph_runtime_state": nested_state},),
    )
