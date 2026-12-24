import json
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from core.workflow.file_reference import build_file_reference
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.errors.file import UploadFileReferenceNotFoundError


def _local_file(file_id: str) -> dict[str, str]:
    return {
        "transfer_method": "local_file",
        "reference": build_file_reference(record_id=file_id),
    }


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
