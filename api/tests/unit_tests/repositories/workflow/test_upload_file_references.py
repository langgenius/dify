import json
from collections.abc import Iterator
from uuid import uuid4

import pytest
from sqlalchemy import Select, Table, event
from sqlalchemy.orm import ORMExecuteState, Session

from core.workflow.file_reference import build_file_reference
from models.tools import ToolFile
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.errors.file import UploadFileReferenceNotFoundError
from tests.helpers.unit.model_factories import make_upload_file


@pytest.fixture
def tool_file(sqlite_session: Session) -> ToolFile:
    """Create an artifact in the test transaction that has no UploadFile row."""
    file = ToolFile(
        tenant_id=str(uuid4()),
        user_id=str(uuid4()),
        conversation_id=None,
        file_key="tools/report.png",
        mimetype="image/png",
        name="report.png",
        size=100,
    )
    sqlite_session.add(file)
    sqlite_session.flush()
    return file


@pytest.fixture
def read_tables(sqlite_session: Session) -> Iterator[list[str]]:
    """Record the tables read through the test session and remove the listener afterward."""
    tables: list[str] = []

    def record(state: ORMExecuteState) -> None:
        if isinstance(state.statement, Select):
            tables.extend(table.name for table in state.statement.get_final_froms() if isinstance(table, Table))

    event.listen(sqlite_session, "do_orm_execute", record)
    try:
        yield tables
    finally:
        event.remove(sqlite_session, "do_orm_execute", record)


def test_new_result_references_resolve_upload_and_tool_files_in_batches(
    sqlite_session: Session, tool_file: ToolFile, read_tables: list[str]
) -> None:
    upload = make_upload_file(tenant_id=tool_file.tenant_id)
    details = ToolFile(
        tenant_id=tool_file.tenant_id,
        user_id=tool_file.user_id,
        conversation_id=None,
        file_key="tools/details.png",
        mimetype="image/png",
        name="details.png",
        size=100,
    )
    sqlite_session.add_all([upload, details])
    tool_reference = build_file_reference(record_id=tool_file.id)
    details_reference = build_file_reference(record_id=details.id)
    upload_reference = build_file_reference(record_id=upload.id)
    results = ({"text": f"Report {tool_reference}, details {details_reference}, upload {upload_reference}"},)

    assert lock_new_workflow_upload_file_references(
        sqlite_session, tenant_id=tool_file.tenant_id, current_result_payloads=results
    ) == {upload.id}
    assert read_tables == ["upload_files", "tool_files"]

    read_tables.clear()
    assert not lock_new_workflow_upload_file_references(
        sqlite_session, tenant_id=tool_file.tenant_id, previous_result_payloads=results, current_result_payloads=results
    )
    assert not read_tables


def test_result_references_only_query_tool_files_on_an_upload_miss(
    sqlite_session: Session, tool_file: ToolFile, read_tables: list[str]
) -> None:
    typed_tool = {"transfer_method": "tool_file", "reference": build_file_reference(record_id=tool_file.id)}
    assert not lock_new_workflow_upload_file_references(
        sqlite_session, tenant_id=tool_file.tenant_id, current_result_payloads=({"text": "Done", "file": typed_tool},)
    )
    assert not read_tables

    upload = make_upload_file(tenant_id=tool_file.tenant_id)
    sqlite_session.add(upload)
    result = {"text": f"Attachment {build_file_reference(record_id=upload.id)}"}
    assert lock_new_workflow_upload_file_references(
        sqlite_session, tenant_id=tool_file.tenant_id, current_result_payloads=(result,)
    ) == {upload.id}
    assert read_tables == ["upload_files"]


@pytest.mark.parametrize("foreign", [False, True], ids=["missing", "foreign-workspace"])
def test_unresolved_result_reference_is_rejected(sqlite_session: Session, tool_file: ToolFile, foreign: bool) -> None:
    tenant_id = str(uuid4()) if foreign else tool_file.tenant_id
    file_id = tool_file.id if foreign else str(uuid4())

    with pytest.raises(UploadFileReferenceNotFoundError) as error:
        lock_new_workflow_upload_file_references(
            sqlite_session,
            tenant_id=tenant_id,
            current_result_payloads=({"text": f"Report {build_file_reference(record_id=file_id)}"},),
        )

    assert error.value.missing_file_ids == (file_id,)


def test_text_reference_outside_execution_results_still_requires_an_upload_file(
    sqlite_session: Session, tool_file: ToolFile, read_tables: list[str]
) -> None:
    with pytest.raises(UploadFileReferenceNotFoundError):
        lock_new_workflow_upload_file_references(
            sqlite_session,
            tenant_id=tool_file.tenant_id,
            current_payloads=({"prompt": f"Report {build_file_reference(record_id=tool_file.id)}"},),
        )

    assert read_tables == ["upload_files"]


@pytest.mark.parametrize("direct", [False, True], ids=["structured-upload", "direct-upload"])
def test_explicit_upload_cannot_reuse_a_previous_tool_file_reference(
    sqlite_session: Session, tool_file: ToolFile, read_tables: list[str], direct: bool
) -> None:
    ref = build_file_reference(record_id=tool_file.id)
    result = {"text": f"Report {ref}"}
    typed_upload = {"transfer_method": "local_file", "reference": ref}

    with pytest.raises(UploadFileReferenceNotFoundError) as error:
        lock_new_workflow_upload_file_references(
            sqlite_session,
            tenant_id=tool_file.tenant_id,
            previous_result_payloads=(result,),
            current_result_payloads=(result,) if direct else (result, typed_upload),
            direct_upload_file_ids=(tool_file.id,) if direct else (),
        )

    assert error.value.missing_file_ids == (tool_file.id,)
    assert read_tables == ["upload_files"]


def test_lock_new_references_handles_tool_schema_with_dict_transfer_method(
    sqlite_session: Session, tool_file: ToolFile, read_tables: list[str]
) -> None:
    upload = make_upload_file(tenant_id=tool_file.tenant_id)
    sqlite_session.add(upload)
    encoded_inputs = json.dumps(
        {
            "agent_backend_request": {
                "composition": {
                    "layers": [
                        {
                            "config": {
                                "tools": [
                                    {
                                        "name": "md_to_docx",
                                        "parameters_json_schema": {
                                            "type": "object",
                                            "properties": {
                                                "docx_template_file": {
                                                    "type": "object",
                                                    "properties": {
                                                        "transfer_method": {
                                                            "enum": ["remote_url"],
                                                            "type": "string",
                                                        },
                                                        "url": {"type": "string"},
                                                    },
                                                }
                                            },
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                }
            },
            "attachment": {"transfer_method": "local_file", "upload_file_id": upload.id},
        }
    )
    results = ({"text": f"Generated {build_file_reference(record_id=tool_file.id)}"},)

    assert lock_new_workflow_upload_file_references(
        sqlite_session,
        tenant_id=tool_file.tenant_id,
        current_payloads=(encoded_inputs,),
        current_result_payloads=results,
    ) == {upload.id}
    assert read_tables == ["upload_files", "tool_files"]
