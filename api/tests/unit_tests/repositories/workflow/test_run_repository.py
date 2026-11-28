from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import override
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.nodes.human_input.entities import FormDefinition, ParagraphInputConfig, UserActionConfig
from core.workflow.nodes.human_input.enums import FormInputType
from core.workflow.nodes.human_input.pause_reason import HumanInputRequired
from graphon.entities.pause_reason import HitlRequired, PauseReasonType
from graphon.enums import WorkflowExecutionStatus
from models import Message
from models.enums import ConversationFromSource, CreatorUserRole, WorkflowRunTriggeredFrom
from models.human_input import HumanInputForm, HumanInputFormRecipient, RecipientType
from models.workflow import WorkflowPause, WorkflowPauseReason, WorkflowRun, WorkflowType
from repositories.workflow.pause_repository import (
    WorkflowPauseRepository,
    _build_human_input_required_reason,
    _PrivateWorkflowPauseEntity,
)
from repositories.workflow.run_repository import DifyAPISQLAlchemyWorkflowRunRepository
from services.workflow.run_entities import WorkflowRunMessageRef, WorkflowRunPauseRecord


class _DeleteRecordingSession(Session):
    def __init__(self) -> None:
        self.deleted_models: list[object] = []

    @override
    def delete(self, instance: object) -> None:
        self.deleted_models.append(instance)


def _build_form_model() -> HumanInputForm:
    expiration_time = datetime(2024, 1, 1, tzinfo=UTC)
    definition = FormDefinition(
        form_content="content",
        inputs=[ParagraphInputConfig(type=FormInputType.PARAGRAPH, output_variable_name="name")],
        user_actions=[UserActionConfig(id="approve", title="Approve")],
        rendered_content="rendered",
        expiration_time=expiration_time,
        default_values={"name": "Alice"},
        node_title="Ask Name",
        display_in_ui=True,
    )
    form = HumanInputForm(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        node_id="node-1",
        form_definition=definition.model_dump_json(),
        rendered_content="rendered",
        expiration_time=expiration_time,
    )
    form.id = "form-1"
    return form


def _build_reason_model() -> WorkflowPauseReason:
    return WorkflowPauseReason(
        pause_id="pause-1",
        type_=PauseReasonType.HITL_REQUIRED,
        form_id="form-1",
        node_id="node-1",
    )


def _recipient(recipient_type: RecipientType, access_token: str) -> HumanInputFormRecipient:
    return HumanInputFormRecipient(
        form_id="form-1",
        delivery_id=f"delivery-{recipient_type.value}",
        recipient_type=recipient_type,
        recipient_payload="{}",
        access_token=access_token,
    )


def test_build_human_input_required_reason_prefers_standalone_web_app_token() -> None:
    reason = _build_human_input_required_reason(
        _build_reason_model(),
        _build_form_model(),
        [
            _recipient(RecipientType.BACKSTAGE, "btok"),
            _recipient(RecipientType.CONSOLE, "ctok"),
            _recipient(RecipientType.STANDALONE_WEB_APP, "wtok"),
        ],
    )

    assert reason.node_title == "Ask Name"
    assert reason.form_content == "rendered"
    assert reason.resolved_default_values == {"name": "Alice"}
    assert not hasattr(reason, "form_token")


def test_build_human_input_required_reason_falls_back_to_console_token() -> None:
    reason = _build_human_input_required_reason(
        _build_reason_model(),
        _build_form_model(),
        [
            _recipient(RecipientType.BACKSTAGE, "btok"),
            _recipient(RecipientType.CONSOLE, "ctok"),
        ],
    )

    assert reason.node_id == "node-1"
    assert reason.actions[0].id == "approve"
    assert not hasattr(reason, "form_token")


def test_workflow_pause_reason_from_entity_persists_hitl_type_for_dify_human_input() -> None:
    reason_model = WorkflowPauseReason.from_entity(
        pause_id="pause-1",
        pause_reason=HumanInputRequired(
            form_id="form-1",
            form_content="content",
            inputs=[],
            actions=[],
            node_id="node-1",
            node_title="Ask Name",
        ),
    )

    assert reason_model.type_ == PauseReasonType.HITL_REQUIRED
    assert reason_model.form_id == "form-1"
    assert reason_model.node_id == "node-1"


def test_workflow_pause_reason_to_entity_restores_graphon_hitl_reason() -> None:
    reason_model = WorkflowPauseReason(
        pause_id="pause-1",
        type_=PauseReasonType.HITL_REQUIRED,
        form_id="form-1",
        node_id="node-1",
    )

    reason = reason_model.to_entity()

    assert isinstance(reason, HitlRequired)
    assert reason.TYPE == PauseReasonType.HITL_REQUIRED
    assert reason.session_id == "form-1"
    assert reason.node_id == "node-1"


def test_private_workflow_pause_entity_preserves_list_shaped_pause_reasons() -> None:
    pause_reasons = [
        HumanInputRequired(
            form_id="form-1",
            form_content="content",
            inputs=[],
            actions=[],
            node_id="node-1",
            node_title="Ask Name",
        )
    ]
    pause_model = WorkflowPause(
        workflow_id="workflow-1",
        workflow_run_id="run-1",
        state_object_key="pause-state",
    )
    pause_model.id = "pause-1"
    entity = _PrivateWorkflowPauseEntity(
        pause_model=pause_model,
        reason_models=[],
        pause_reasons=pause_reasons,
    )

    result = entity.get_pause_reasons()

    assert isinstance(result, list)
    assert result == pause_reasons


def _message(*, message_id: str, app_id: str, workflow_run_id: str, conversation_id: str) -> Message:
    message = Message(
        app_id=app_id,
        conversation_id=conversation_id,
        query="query",
        message={"role": "user", "content": "query"},
        answer="answer",
        message_unit_price=Decimal("0.0001"),
        answer_unit_price=Decimal("0.0001"),
        currency="USD",
        from_source=ConversationFromSource.API,
    )
    message.id = message_id
    message._inputs = {}
    message.workflow_run_id = workflow_run_id
    return message


def _workflow_run(*, run_id: str, tenant_id: str, status: WorkflowExecutionStatus) -> WorkflowRun:
    return WorkflowRun(
        id=run_id,
        tenant_id=tenant_id,
        app_id="app-1",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        version="1",
        graph="{}",
        inputs="{}",
        status=status,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )


@pytest.mark.parametrize(
    ("tenant_id", "app_id", "workflow_run_id", "should_bind"),
    [
        ("tenant-1", "app-1", "run-1", True),
        ("tenant-2", "app-1", "run-1", False),
        ("tenant-1", "app-2", "run-1", False),
        ("tenant-1", "app-1", "missing-run", False),
    ],
)
def test_bind_workflow_task_only_binds_the_matching_run(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    tenant_id: str,
    app_id: str,
    workflow_run_id: str,
    should_bind: bool,
) -> None:
    run = _workflow_run(run_id="run-1", tenant_id="tenant-1", status=WorkflowExecutionStatus.RUNNING)
    other_run = _workflow_run(run_id="run-2", tenant_id="tenant-1", status=WorkflowExecutionStatus.RUNNING)
    sqlite_session.add_all([run, other_run])
    sqlite_session.commit()
    repository = DifyAPISQLAlchemyWorkflowRunRepository(session_maker=sqlite_session_factory)

    repository.bind_workflow_task(
        tenant_id=tenant_id,
        app_id=app_id,
        workflow_run_id=workflow_run_id,
        task_id="task-1",
    )

    sqlite_session.expire_all()
    assert run.task_id == ("task-1" if should_bind else None)
    assert other_run.task_id is None


def test_bind_workflow_task_preserves_the_first_binding(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    run = _workflow_run(run_id="run-1", tenant_id="tenant-1", status=WorkflowExecutionStatus.RUNNING)
    sqlite_session.add(run)
    sqlite_session.commit()
    repository = DifyAPISQLAlchemyWorkflowRunRepository(session_maker=sqlite_session_factory)

    repository.bind_workflow_task(tenant_id="tenant-1", app_id="app-1", workflow_run_id="run-1", task_id="first-task")
    repository.bind_workflow_task(tenant_id="tenant-1", app_id="app-1", workflow_run_id="run-1", task_id="second-task")

    sqlite_session.expire_all()
    assert run.task_id == "first-task"


def test_get_message_refs_filters_by_app_and_returns_lightweight_records(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sqlite_session.add_all(
        [
            _message(message_id="msg-1", app_id="app-1", workflow_run_id="run-1", conversation_id="conv-1"),
            _message(message_id="msg-2", app_id="app-2", workflow_run_id="run-2", conversation_id="conv-2"),
        ]
    )
    sqlite_session.commit()
    repository = DifyAPISQLAlchemyWorkflowRunRepository(session_maker=sqlite_session_factory)

    result = repository.get_message_refs(
        app_id="app-1",
        workflow_run_ids=["run-1", "run-2"],
    )

    assert result == {
        "run-1": WorkflowRunMessageRef(message_id="msg-1", conversation_id="conv-1"),
    }


def test_get_pause_record_scopes_the_workflow_run_to_the_workspace(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    sqlite_session.add(
        _workflow_run(
            run_id="run-1",
            tenant_id="tenant-1",
            status=WorkflowExecutionStatus.SUCCEEDED,
        )
    )
    sqlite_session.commit()
    repository = DifyAPISQLAlchemyWorkflowRunRepository(session_maker=sqlite_session_factory)

    assert repository.get_pause_record(sqlite_session, workspace_id="tenant-2", workflow_run_id="run-1") is None
    assert repository.get_pause_record(
        sqlite_session,
        workspace_id="tenant-1",
        workflow_run_id="run-1",
    ) == WorkflowRunPauseRecord(
        status=WorkflowExecutionStatus.SUCCEEDED,
        pause=None,
    )


def test_get_pause_record_loads_reasons_and_tokens_in_one_repository_call(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    workflow_run = _workflow_run(
        run_id="run-1",
        tenant_id="tenant-1",
        status=WorkflowExecutionStatus.PAUSED,
    )
    pause = WorkflowPause(
        workflow_id=workflow_run.workflow_id,
        workflow_run_id=workflow_run.id,
        state_object_key="pause-state",
    )
    pause.id = "pause-1"
    reason = WorkflowPauseReason(
        pause_id=pause.id,
        type_=PauseReasonType.HITL_REQUIRED,
        form_id="form-1",
        node_id="node-1",
    )
    recipient = HumanInputFormRecipient(
        form_id="form-1",
        delivery_id="delivery-1",
        recipient_type=RecipientType.CONSOLE,
        recipient_payload="{}",
        access_token="form-token",
    )
    sqlite_session.add_all([workflow_run, pause, reason, recipient])
    sqlite_session.commit()
    repository = DifyAPISQLAlchemyWorkflowRunRepository(session_maker=sqlite_session_factory)

    result = repository.get_pause_record(sqlite_session, workspace_id="tenant-1", workflow_run_id="run-1")

    assert result is not None
    assert result.status == WorkflowExecutionStatus.PAUSED
    assert result.pause is not None
    assert result.pause.paused_at == pause.created_at
    reasons = repository.get_legacy_pause_reasons(sqlite_session, result.pause.id)
    assert len(reasons) == 1
    assert isinstance(reasons[0], HumanInputRequired)
    assert reasons[0].form_id == "form-1"
    assert repository.get_legacy_form_tokens(sqlite_session, form_ids=["form-1"]) == {"form-1": "form-token"}


def test_get_workflow_pause_loads_pause_and_reasons_with_projected_run(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    run = _workflow_run(run_id="run-1", tenant_id="tenant-1", status=WorkflowExecutionStatus.PAUSED)
    pause = WorkflowPause(workflow_id=run.workflow_id, workflow_run_id=run.id, state_object_key="pause-state")
    pause.id = "pause-1"
    sqlite_session.add_all([run, pause, _build_reason_model(), _build_form_model()])
    sqlite_session.commit()
    repository = DifyAPISQLAlchemyWorkflowRunRepository(session_maker=sqlite_session_factory)

    result = repository.get_workflow_pause("run-1")

    assert result is not None
    assert result.id == "pause-1"
    assert result.workflow_execution_id == "run-1"
    assert result.paused_at == pause.created_at
    assert result.resumed_at is None
    reasons = result.get_pause_reasons()
    assert len(reasons) == 1
    assert isinstance(reasons[0], HumanInputRequired)
    assert reasons[0].form_id == "form-1"
    assert reasons[0].resolved_default_values == {"name": "Alice"}


def test_get_workflow_pause_rejects_missing_run(sqlite_session_factory: sessionmaker[Session]) -> None:
    repository = DifyAPISQLAlchemyWorkflowRunRepository(session_maker=sqlite_session_factory)

    with pytest.raises(ValueError, match="WorkflowRun not found: missing-run"):
        repository.get_workflow_pause("missing-run")


def test_delete_pause_model_deletes_record_when_state_object_delete_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    pause_model = WorkflowPause(
        workflow_id="workflow-1",
        workflow_run_id="run-1",
        state_object_key="workflow-state.json",
    )
    pause_model.id = "pause-1"
    session = _DeleteRecordingSession()

    with (
        patch(
            "repositories.workflow.pause_repository.storage.delete",
            side_effect=PermissionError("DeleteObject denied"),
        ) as delete_state_object,
        caplog.at_level(logging.ERROR, logger="repositories.workflow.run_repository"),
    ):
        WorkflowPauseRepository._delete_pause_model(session, pause_model)

    delete_state_object.assert_called_once_with(pause_model.state_object_key)
    assert session.deleted_models == [pause_model]
    assert "pause_id=pause-1" in caplog.text
    assert "workflow_run_id=run-1" in caplog.text
    assert "object_key=workflow-state.json" in caplog.text
    assert caplog.records[-1].exc_info is not None
