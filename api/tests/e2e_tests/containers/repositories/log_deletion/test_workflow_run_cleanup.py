import json
from time import monotonic
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.enums import WorkflowRunTriggeredFrom
from models.model import UploadFile
from models.workflow import WorkflowRun, WorkflowType
from repositories.log_deletion.workflow_run_cleanup import (
    collect_workflow_run_cleanup_artifacts,
    delete_workflow_runs_in_session,
)
from services.file_adapters import build_log_deletion_file_cleanup
from tests.helpers.unit.model_factories import make_upload_file


def test_malformed_workflow_file_id_does_not_block_reclamation(db_session_with_containers: Session) -> None:
    """A malformed ID in a finished run would abort the entire PostgreSQL UUID lookup."""
    sessions = sessionmaker(bind=db_session_with_containers.get_bind(), expire_on_commit=False)
    tenant_id, app_id, account_id = str(uuid4()), str(uuid4()), str(uuid4())
    upload = make_upload_file(tenant_id=tenant_id, created_by=account_id)
    run = WorkflowRun(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_id=str(uuid4()),
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="2026-05-01",
        status=WorkflowExecutionStatus.SUCCEEDED,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=account_id,
        inputs=json.dumps({"document": {"transfer_method": "local_file", "upload_file_id": upload.id}}),
        outputs=json.dumps({"image": {"file_kind": "upload_file", "file_id": "invalid"}}),
    )
    with sessions.begin() as session:
        session.add_all([run, upload])

    with sessions.begin() as session:
        artifacts = collect_workflow_run_cleanup_artifacts(session, tenant_id=tenant_id, run_ids=[run.id])
        delete_workflow_runs_in_session(session, tenant_id=tenant_id, app_id=app_id, run_ids=[run.id])

    assert artifacts.candidate_upload_file_ids == (upload.id,)
    deleted: list[str] = []
    reclaim = build_log_deletion_file_cleanup(session_factory=sessions, delete_blob=deleted.append)
    released = reclaim(
        tenant_id=tenant_id,
        task_id=str(uuid4()),
        upload_file_ids=artifacts.candidate_upload_file_ids,
        tool_file_ids=(),
        deadline=monotonic() + 45,
    )
    assert released == (upload.id,)
    assert deleted == [upload.key]
    assert db_session_with_containers.get(UploadFile, upload.id) is None
    assert db_session_with_containers.get(WorkflowRun, run.id) is None
