import logging
import sys
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from types import ModuleType
from typing import override
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

import tasks.remove_app_and_related_data_task as remove_app_task_module
from enums import DeploymentEdition
from enums.creator import CreatorUserRole
from extensions.application_services import external_agent_lifecycle
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.variables.segments import StringSegment
from graphon.variables.types import SegmentType
from libs.archive_storage import ArchiveStorageNotConfiguredError
from models import AccountWebApp, AppModelConfig, AppStar, UploadFile
from models.agent import WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.end_user_connection import AppConnection, EndUserConnection, SessionConnection
from models.enums import WorkflowRunTriggeredFrom
from models.workflow import (
    ExecutionOffLoadType,
    WorkflowArchiveLog,
    WorkflowDraftVariable,
    WorkflowDraftVariableFile,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from services.external_agents.retention import ExternalDeletionKind
from services.network_access_group_service import NetworkAccessGroupUpstreamError
from tasks.remove_app_and_related_data_task import (
    _delete_account_webapps,
    _delete_app_connections,
    _delete_app_stars,
    _delete_app_workflow_archive_logs,
    _delete_archived_workflow_run_files,
    _delete_draft_variable_offload_data,
    _delete_draft_variables,
    _delete_workflow_agent_node_bindings,
    delete_draft_variables_batch,
)
from tests.helpers.end_user_connection_contract import new_app_selection, new_connection, new_session_selection
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_app, make_upload_file


@pytest.fixture(autouse=True)
def external_fence_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ExternalDeletionKind, str]]:
    """Record the external invocation fence at the composition boundary."""
    calls: list[tuple[str, ExternalDeletionKind, str]] = []

    def fence(tenant_id: str, kind: ExternalDeletionKind, owner_id: str) -> None:
        calls.append((tenant_id, kind, owner_id))

    monkeypatch.setattr(external_agent_lifecycle, "fence_external_parent", fence)
    return calls


@dataclass
class _NetworkAccessGroups:
    failure: Exception | None = None
    calls: list[tuple[str, str]] = field(default_factory=list)

    def cleanup_app_binding(self, *, workspace_id: str, app_id: str) -> bool:
        self.calls.append((workspace_id, app_id))
        if self.failure is not None:
            raise self.failure
        return True


@dataclass(frozen=True)
class _ApplicationServices:
    network_access_groups: _NetworkAccessGroups


@dataclass
class _DeleteStorage:
    failures: list[Exception | None] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)

    def delete(self, key: str) -> None:
        self.deleted.append(key)
        if self.failures:
            failure = self.failures.pop(0)
            if failure is not None:
                raise failure


@dataclass
class _TransactionWatch:
    """Count real Session transactions while cleanup runs."""

    open_count: int = 0
    begun: int = 0

    def begin(self, session: Session, transaction: SessionTransaction, connection: Connection) -> None:
        del session, transaction, connection
        self.open_count += 1
        self.begun += 1

    def end(self, session: Session, transaction: SessionTransaction) -> None:
        del session, transaction
        self.open_count -= 1


def _ignore_tenant_app(tenant_id: str, app_id: str) -> None:
    del tenant_id, app_id


def _ignore_session(tenant_id: str, app_id: str, *, session_maker: sessionmaker[Session]) -> None:
    del tenant_id, app_id, session_maker


def _ignore_draft(app_id: str, *, session_maker: sessionmaker[Session]) -> int:
    del app_id, session_maker
    return 0


def _ignore_variables(*, app_id: str) -> None:
    del app_id


def _silent_steps() -> remove_app_task_module.AppCleanupSteps:
    """Cleanup steps that do no work, with each parameter typed as in production."""

    return remove_app_task_module.AppCleanupSteps(
        schedule_binding_cleanup=_ignore_tenant_app,
        cleanup_storage=_ignore_tenant_app,
        delete_evaluation_data=_ignore_tenant_app,
        delete_model_configs=_ignore_session,
        delete_site=_ignore_session,
        delete_mcp_servers=_ignore_session,
        delete_api_tokens=_ignore_session,
        delete_resource_access_tokens=_ignore_tenant_app,
        delete_installed_apps=_ignore_session,
        delete_stars=_ignore_session,
        delete_account_webapps=_ignore_session,
        delete_installed_app_connections=_ignore_session,
        delete_app_connections=_ignore_tenant_app,
        delete_recommended_apps=_ignore_session,
        delete_annotation_data=_ignore_session,
        delete_dataset_joins=_ignore_session,
        delete_workflow_agent_node_bindings=_ignore_tenant_app,
        delete_workflows=_ignore_session,
        delete_workflow_node_executions=_ignore_tenant_app,
        delete_workflow_runs=_ignore_tenant_app,
        delete_workflow_app_logs=_ignore_session,
        delete_workflow_archive_logs=_ignore_session,
        delete_archived_workflow_run_files=_ignore_tenant_app,
        delete_conversations=_ignore_session,
        delete_messages=_ignore_session,
        delete_workflow_tool_providers=_ignore_session,
        delete_tag_bindings=_ignore_session,
        delete_trace_app_configs=_ignore_session,
        delete_conversation_variables=_ignore_variables,
        delete_draft_variables=_ignore_draft,
        delete_triggers=_ignore_session,
        delete_plugin_triggers=_ignore_session,
        delete_webhook_triggers=_ignore_session,
        delete_schedule_plans=_ignore_session,
        delete_trigger_logs=_ignore_session,
        cleanup_uploads=_ignore_tenant_app,
        delete_end_users=_ignore_session,
    )


def _record_tenant_app(events: list[str], label: str) -> remove_app_task_module._TenantAppStep:
    def record(tenant_id: str, app_id: str) -> None:
        del tenant_id, app_id
        events.append(label)

    return record


def _record_session(events: list[str], label: str) -> remove_app_task_module._TenantAppSessionStep:
    def record(tenant_id: str, app_id: str, *, session_maker: sessionmaker[Session]) -> None:
        del tenant_id, app_id, session_maker
        events.append(label)

    return record


def _record_draft(events: list[str], label: str) -> remove_app_task_module._DraftVariablesStep:
    def record(app_id: str, *, session_maker: sessionmaker[Session]) -> int:
        del app_id, session_maker
        events.append(label)
        return 0

    return record


def _record_variables(events: list[str], label: str) -> remove_app_task_module._ConversationVariablesStep:
    def record(*, app_id: str) -> None:
        del app_id
        events.append(label)

    return record


def _recording_steps(events: list[str]) -> remove_app_task_module.AppCleanupSteps:
    """Record each cleanup step under the name the orchestration tests already assert."""

    return remove_app_task_module.AppCleanupSteps(
        schedule_binding_cleanup=_ignore_tenant_app,
        cleanup_storage=_record_tenant_app(events, "cleanup_app_storage"),
        delete_evaluation_data=_record_tenant_app(events, "_delete_app_evaluation_data"),
        delete_model_configs=_record_session(events, "_delete_app_model_configs"),
        delete_site=_record_session(events, "_delete_app_site"),
        delete_mcp_servers=_record_session(events, "_delete_app_mcp_servers"),
        delete_api_tokens=_record_session(events, "_delete_app_api_tokens"),
        delete_resource_access_tokens=_record_tenant_app(events, "_delete_app_resource_access_token_relations"),
        delete_installed_apps=_record_session(events, "_delete_installed_apps"),
        delete_stars=_record_session(events, "_delete_app_stars"),
        delete_account_webapps=_record_session(events, "_delete_account_webapps"),
        delete_installed_app_connections=_record_session(events, "_delete_installed_app_connections"),
        delete_app_connections=_record_tenant_app(events, "_delete_app_connections"),
        delete_recommended_apps=_record_session(events, "_delete_recommended_apps"),
        delete_annotation_data=_record_session(events, "_delete_app_annotation_data"),
        delete_dataset_joins=_record_session(events, "_delete_app_dataset_joins"),
        delete_workflow_agent_node_bindings=_record_tenant_app(events, "_delete_workflow_agent_node_bindings"),
        delete_workflows=_record_session(events, "_delete_app_workflows"),
        delete_workflow_node_executions=_record_tenant_app(events, "_delete_app_workflow_node_executions"),
        delete_workflow_runs=_record_tenant_app(events, "_delete_app_workflow_runs"),
        delete_workflow_app_logs=_record_session(events, "_delete_app_workflow_app_logs"),
        delete_workflow_archive_logs=_record_session(events, "_delete_app_workflow_archive_logs"),
        delete_archived_workflow_run_files=_record_tenant_app(events, "_delete_archived_workflow_run_files"),
        delete_conversations=_record_session(events, "_delete_app_conversations"),
        delete_messages=_record_session(events, "_delete_app_messages"),
        delete_workflow_tool_providers=_record_session(events, "_delete_workflow_tool_providers"),
        delete_tag_bindings=_record_session(events, "_delete_app_tag_bindings"),
        delete_trace_app_configs=_record_session(events, "_delete_trace_app_configs"),
        delete_conversation_variables=_record_variables(events, "_delete_conversation_variables"),
        delete_draft_variables=_record_draft(events, "_delete_draft_variables"),
        delete_triggers=_record_session(events, "_delete_app_triggers"),
        delete_plugin_triggers=_record_session(events, "_delete_workflow_plugin_triggers"),
        delete_webhook_triggers=_record_session(events, "_delete_workflow_webhook_triggers"),
        delete_schedule_plans=_record_session(events, "_delete_workflow_schedule_plans"),
        delete_trigger_logs=_record_session(events, "_delete_workflow_trigger_logs"),
        cleanup_uploads=_record_tenant_app(events, "cleanup_app_uploads"),
        delete_end_users=_record_session(events, "_delete_end_users"),
    )


@contextmanager
def _watch_transactions() -> Generator[_TransactionWatch]:
    """Observe real Session transactions without replacing the session factory.

    Precondition: this watch is the only ``after_begin`` / ``after_transaction_end``
    listener installed for the assertion. Postcondition: both listeners are removed,
    including when the body raises.
    """
    watch = _TransactionWatch()
    event.listen(Session, "after_begin", watch.begin)
    event.listen(Session, "after_transaction_end", watch.end)
    try:
        yield watch
    finally:
        event.remove(Session, "after_begin", watch.begin)
        event.remove(Session, "after_transaction_end", watch.end)


@dataclass
class _ArchiveStorage:
    keys: list[str] = field(default_factory=list)
    list_failure: Exception | None = None
    delete_failures: list[Exception | None] = field(default_factory=list)
    listed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)

    def list_objects(self, prefix: str) -> list[str]:
        self.listed.append(prefix)
        if self.list_failure is not None:
            raise self.list_failure
        return self.keys

    def delete_object(self, key: str) -> None:
        self.deleted.append(key)
        if self.delete_failures:
            failure = self.delete_failures.pop(0)
            if failure is not None:
                raise failure


def test_app_connection_cleanup_preserves_credentials_and_other_apps(sqlite_session: Session) -> None:
    connection = new_connection()
    app_selection = new_app_selection(connection)
    session_selection = replace(new_session_selection(connection), app_id=app_selection.app_id)
    kept = new_app_selection(connection)
    sqlite_session.add(connection)
    sqlite_session.flush()
    sqlite_session.add_all([app_selection, session_selection, kept])
    sqlite_session.commit()

    _delete_app_connections(connection.tenant_id, app_selection.app_id)
    _delete_app_connections(connection.tenant_id, app_selection.app_id)

    sqlite_session.expunge_all()
    assert sqlite_session.get(AppConnection, app_selection.id) is None
    assert sqlite_session.get(SessionConnection, session_selection.id) is None
    assert sqlite_session.get(AppConnection, kept.id) is not None
    assert sqlite_session.get(EndUserConnection, connection.id) == connection


def test_delete_workflow_agent_node_bindings_is_scoped_to_tenant_and_app(sqlite_session: Session) -> None:
    target = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version="draft",
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config={},
    )
    kept = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-2",
        workflow_id="workflow-2",
        workflow_version="draft",
        node_id="node-2",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="agent-2",
        current_snapshot_id="snapshot-2",
        node_job_config={},
    )
    other_tenant = WorkflowAgentNodeBinding(
        tenant_id="tenant-2",
        app_id="app-1",
        workflow_id="workflow-3",
        workflow_version="draft",
        node_id="node-3",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="agent-3",
        current_snapshot_id="snapshot-3",
        node_job_config={},
    )
    sqlite_session.add_all([target, kept, other_tenant])
    sqlite_session.commit()
    target_id = target.id
    kept_id = kept.id
    other_tenant_id = other_tenant.id

    _delete_workflow_agent_node_bindings("tenant-1", "app-1")

    sqlite_session.expire_all()
    assert sqlite_session.get(WorkflowAgentNodeBinding, target_id) is None
    assert sqlite_session.get(WorkflowAgentNodeBinding, kept_id) is not None
    assert sqlite_session.get(WorkflowAgentNodeBinding, other_tenant_id) is not None


def test_app_cleanup_removes_agent_bindings_before_workflows(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    events: list[str] = []
    connection = replace(new_connection(), tenant_id="tenant-1")
    selections = [
        replace(new_app_selection(connection), app_id="app-1"),
        replace(new_session_selection(connection), app_id="app-1"),
    ]
    sqlite_session.add(connection)
    sqlite_session.flush()
    sqlite_session.add_all(selections)
    sqlite_session.commit()
    sqlite_session.expunge_all()
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

    def delete_bindings(tenant_id: str, app_id: str) -> None:
        assert (tenant_id, app_id) == ("tenant-1", "app-1")
        events.append("bindings")

    def delete_workflows(tenant_id: str, app_id: str, *, session_maker: sessionmaker[Session]) -> None:
        assert (tenant_id, app_id) == ("tenant-1", "app-1")
        assert session_maker is remove_app_task_module.session_factory.get_session_maker()
        events.append("workflows")

    def record_executions(tenant_id: str, app_id: str) -> None:
        del tenant_id, app_id
        events.append("executions")

    def record_runs(tenant_id: str, app_id: str) -> None:
        del tenant_id, app_id
        events.append("runs")

    steps = replace(
        _silent_steps(),
        delete_app_connections=remove_app_task_module._delete_app_connections,
        delete_workflow_agent_node_bindings=delete_bindings,
        delete_workflows=delete_workflows,
        delete_workflow_node_executions=record_executions,
        delete_workflow_runs=record_runs,
    )
    remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1", steps=steps)

    assert events == ["bindings", "workflows", "executions", "runs"]
    assert all(sqlite_session.get(type(selection), selection.id) is None for selection in selections)
    assert sqlite_session.get(EndUserConnection, connection.id) == connection


def test_app_cleanup_removes_legacy_workflow_tool_execution_before_its_owner_run(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    tenant_id = "tenant-1"
    app_id = "root-app"
    workflow_run_id = "legacy-run"
    execution_id = "legacy-tool-execution"
    apply_config_overrides(
        monkeypatch,
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        API_WORKFLOW_NODE_EXECUTION_REPOSITORY=(
            "repositories.sqlalchemy_api_workflow_node_execution_repository."
            "DifyAPISQLAlchemyWorkflowNodeExecutionRepository"
        ),
        API_WORKFLOW_RUN_REPOSITORY=(
            "repositories.sqlalchemy_api_workflow_run_repository.DifyAPISQLAlchemyWorkflowRunRepository"
        ),
    )
    monkeypatch.setattr(
        type(remove_app_task_module.db),
        "engine",
        property(lambda _self: sqlite_session_factory.kw["bind"]),
    )
    steps = replace(
        _silent_steps(),
        delete_workflow_node_executions=remove_app_task_module._delete_app_workflow_node_executions,
        delete_workflow_runs=remove_app_task_module._delete_app_workflow_runs,
    )

    with sqlite_session_factory.begin() as session:
        session.add(
            WorkflowRun(
                id=workflow_run_id,
                tenant_id=tenant_id,
                app_id=app_id,
                workflow_id="root-workflow",
                type=WorkflowType.WORKFLOW,
                triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                version="1",
                graph="{}",
                inputs="{}",
                status=WorkflowExecutionStatus.SUCCEEDED,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account-1",
            )
        )
        session.add(
            WorkflowNodeExecutionModel(
                id=execution_id,
                tenant_id=tenant_id,
                app_id="source-app",
                workflow_id="source-workflow",
                workflow_run_id=workflow_run_id,
                node_id="tool-node",
                node_type="tool",
                title="Legacy workflow tool",
                index=1,
                triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL,
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account-1",
                process_data=None,
            )
        )
        session.add(
            WorkflowNodeExecutionOffload(
                tenant_id=tenant_id,
                app_id="source-app",
                node_execution_id=execution_id,
                type_=ExecutionOffLoadType.PROCESS_DATA,
                file_id="offload-file-1",
            )
        )

    remove_app_task_module.remove_app_and_related_data_task.run(tenant_id=tenant_id, app_id=app_id, steps=steps)

    with sqlite_session_factory() as session:
        assert session.get(WorkflowNodeExecutionModel, execution_id) is None
        assert session.scalar(select(func.count()).select_from(WorkflowNodeExecutionOffload)) == 0
        assert session.get(WorkflowRun, workflow_run_id) is None


def test_cloud_app_cleanup_schedules_independent_binding_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    calls: list[tuple[dict[str, str], int]] = []

    def apply_async(*, kwargs: dict[str, str], countdown: int) -> None:
        calls.append((kwargs, countdown))

    monkeypatch.setattr(
        remove_app_task_module.cleanup_app_network_access_group_binding_task,
        "apply_async",
        apply_async,
    )

    remove_app_task_module._schedule_app_network_access_group_binding_cleanup("tenant-1", "app-1")

    assert calls == [({"tenant_id": "tenant-1", "app_id": "app-1"}, 10)]


def test_community_app_cleanup_does_not_schedule_binding_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    calls: list[tuple[dict[str, str], int]] = []

    def apply_async(*, kwargs: dict[str, str], countdown: int) -> None:
        calls.append((kwargs, countdown))

    monkeypatch.setattr(
        remove_app_task_module.cleanup_app_network_access_group_binding_task,
        "apply_async",
        apply_async,
    )

    remove_app_task_module._schedule_app_network_access_group_binding_cleanup("tenant-1", "app-1")

    assert calls == []


def test_independent_binding_cleanup_task_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    network_access_groups = _NetworkAccessGroups()
    application_services = _ApplicationServices(network_access_groups=network_access_groups)
    application_services_module = ModuleType("extensions.ext_application_services")
    setattr(application_services_module, "application_services", lambda: application_services)  # noqa: B010
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    with patch.dict(
        sys.modules,
        {"extensions.ext_application_services": application_services_module},
    ):
        remove_app_task_module.cleanup_app_network_access_group_binding_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
        )

    assert network_access_groups.calls == [("tenant-1", "app-1")]
    assert remove_app_task_module.cleanup_app_network_access_group_binding_task.max_retries == 24


def test_independent_binding_cleanup_task_retries_with_exponential_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upstream_error = NetworkAccessGroupUpstreamError(unavailable=False)
    retry_error = RuntimeError("retry scheduled")
    network_access_groups = _NetworkAccessGroups(failure=upstream_error)
    application_services = _ApplicationServices(network_access_groups=network_access_groups)
    application_services_module = ModuleType("extensions.ext_application_services")
    setattr(application_services_module, "application_services", lambda: application_services)  # noqa: B010
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    retry_calls: list[tuple[Exception, int]] = []

    def retry(*, exc: Exception, countdown: int) -> None:
        retry_calls.append((exc, countdown))
        raise retry_error

    with (
        patch.dict(
            sys.modules,
            {"extensions.ext_application_services": application_services_module},
        ),
        pytest.raises(RuntimeError, match="retry scheduled"),
    ):
        remove_app_task_module.cleanup_app_network_access_group_binding_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            retry=retry,
        )

    assert retry_calls == [(upstream_error, 15)]
    assert remove_app_task_module._network_access_binding_cleanup_retry_delay(5) == 480
    assert remove_app_task_module._network_access_binding_cleanup_retry_delay(6) == 600
    assert remove_app_task_module._network_access_binding_cleanup_retry_delay(24) == 600


@pytest.mark.parametrize("failed_delete_number", [1, 2])
def test_app_cleanup_retries_remaining_model_configs_after_a_real_delete_failure(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    failed_delete_number: int,
) -> None:
    apply_config_overrides(
        monkeypatch,
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
    )
    # Keep model-config deletion real and skip the unrelated cleanup owners.
    steps = replace(_silent_steps(), delete_model_configs=remove_app_task_module._delete_app_model_configs)
    with sqlite_session_factory() as session:
        session.add_all(
            [AppModelConfig(app_id="app-1"), AppModelConfig(app_id="app-1"), AppModelConfig(app_id="other-app")]
        )
        session.commit()
        engine = session.get_bind()

    delete_attempts = 0

    def fail_model_config_delete(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        nonlocal delete_attempts
        if statement.startswith("DELETE FROM app_model_configs"):
            delete_attempts += 1
            if delete_attempts == failed_delete_number:
                raise RuntimeError("model config database unavailable")

    event.listen(engine, "before_cursor_execute", fail_model_config_delete)
    try:
        with pytest.raises(RuntimeError, match="model config database unavailable"):
            remove_app_task_module.remove_app_and_related_data_task.run(
                tenant_id="tenant-1", app_id="app-1", steps=steps
            )
    finally:
        event.remove(engine, "before_cursor_execute", fail_model_config_delete)

    # Only the failing record survives: the other record is still deleted in the
    # same attempt whether it was selected before or after the failure.
    with sqlite_session_factory() as session:
        assert (
            session.scalar(select(func.count()).select_from(AppModelConfig).where(AppModelConfig.app_id == "app-1"))
            == 1
        )

    remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1", steps=steps)

    with sqlite_session_factory() as session:
        assert (
            session.scalar(select(func.count()).select_from(AppModelConfig).where(AppModelConfig.app_id == "app-1"))
            == 0
        )
        assert (
            session.scalar(select(func.count()).select_from(AppModelConfig).where(AppModelConfig.app_id == "other-app"))
            == 1
        )


def _isolate_cleanup_steps(
    monkeypatch: pytest.MonkeyPatch, events: list[str]
) -> remove_app_task_module.AppCleanupSteps:
    """Record every cleanup step without replacing module attributes."""

    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    return _recording_steps(events)


def test_app_cleanup_runs_every_later_step_after_one_step_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    steps = _isolate_cleanup_steps(monkeypatch, events)

    def fail_site(tenant_id: str, app_id: str, *, session_maker: sessionmaker[Session]) -> None:
        del tenant_id, app_id, session_maker
        events.append("_delete_app_site")
        raise RuntimeError("site row is locked")

    def fail_triggers(tenant_id: str, app_id: str, *, session_maker: sessionmaker[Session]) -> None:
        del tenant_id, app_id, session_maker
        events.append("_delete_app_triggers")
        raise RuntimeError("trigger row is locked")

    with pytest.raises(remove_app_task_module.AppCleanupIncompleteError) as raised:
        remove_app_task_module.remove_app_and_related_data_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            steps=replace(steps, delete_site=fail_site, delete_triggers=fail_triggers),
        )

    # One failure must not strand the steps after it; both failures are reported once.
    assert raised.value.failures == ("site: site row is locked", "app triggers: trigger row is locked")
    for later_step in (
        "_delete_app_conversations",
        "_delete_app_messages",
        "_delete_app_triggers",
        "_delete_workflow_trigger_logs",
        "cleanup_app_uploads",
    ):
        assert later_step in events
    assert events.index("_delete_app_site") < events.index("_delete_app_messages")
    # EndUser rows rediscover App-owned uploads; an incomplete attempt keeps them for its retry.
    assert "_delete_end_users" not in events


def test_app_cleanup_keeps_storage_evidence_rows_while_storage_cleanup_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    steps = _isolate_cleanup_steps(monkeypatch, events)

    def fail_storage(tenant_id: str, app_id: str) -> None:
        del tenant_id, app_id
        raise RuntimeError("object storage unavailable")

    with pytest.raises(remove_app_task_module.AppCleanupIncompleteError, match="object storage unavailable"):
        remove_app_task_module.remove_app_and_related_data_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            steps=replace(steps, cleanup_storage=fail_storage),
        )

    for evidence_step in (
        "_delete_app_workflows",
        "_delete_app_workflow_node_executions",
        "_delete_app_workflow_runs",
        "_delete_app_conversations",
        "_delete_app_messages",
        "_delete_end_users",
    ):
        assert evidence_step not in events
    for independent_step in ("_delete_app_model_configs", "_delete_app_triggers", "_delete_workflow_trigger_logs"):
        assert independent_step in events


def test_app_cleanup_retries_through_celery_with_the_failure_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    steps = _isolate_cleanup_steps(monkeypatch, events)

    def fail_messages(tenant_id: str, app_id: str, *, session_maker: sessionmaker[Session]) -> None:
        assert (tenant_id, app_id) == ("tenant-1", "app-1")
        assert session_maker is remove_app_task_module.session_factory.get_session_maker()
        raise RuntimeError("message row is locked")

    retry_error = RuntimeError("retry scheduled")
    retry_calls: list[tuple[Exception, int]] = []

    def retry(*, exc: Exception, countdown: int) -> None:
        retry_calls.append((exc, countdown))
        raise retry_error

    with pytest.raises(RuntimeError, match="retry scheduled"):
        remove_app_task_module.remove_app_and_related_data_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            delete_app_messages=fail_messages,
            retry=retry,
            steps=steps,
        )

    assert len(retry_calls) == 1
    error, countdown = retry_calls[0]
    assert isinstance(error, remove_app_task_module.AppCleanupIncompleteError)
    assert error.failures == ("messages: message row is locked",)
    assert countdown == 60


def test_app_cleanup_completes_and_removes_end_users_when_every_step_succeeds(
    monkeypatch: pytest.MonkeyPatch,
    external_fence_calls: list[tuple[str, ExternalDeletionKind, str]],
) -> None:
    events: list[str] = []
    steps = _isolate_cleanup_steps(monkeypatch, events)

    def schedule_binding_cleanup(tenant_id: str, app_id: str) -> None:
        assert external_fence_calls == [(tenant_id, ExternalDeletionKind.APP, app_id)]
        events.append("network access cleanup")

    remove_app_task_module.remove_app_and_related_data_task.run(
        tenant_id="tenant-1",
        app_id="app-1",
        steps=replace(steps, schedule_binding_cleanup=schedule_binding_cleanup),
    )

    assert events[:2] == ["network access cleanup", "cleanup_app_storage"]
    assert events[-2:] == ["cleanup_app_uploads", "_delete_end_users"]


def test_parent_retries_without_cleanup_when_external_fence_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed deletion fence preserves all evidence for the retry."""
    events: list[str] = []
    steps = _isolate_cleanup_steps(monkeypatch, events)
    fence_error = RuntimeError("external fence unavailable")
    retry_error = RuntimeError("parent retry scheduled")
    retry_calls: list[tuple[Exception, int]] = []

    def fail_fence(tenant_id: str, kind: ExternalDeletionKind, owner_id: str) -> None:
        assert (tenant_id, kind, owner_id) == ("tenant-1", ExternalDeletionKind.APP, "app-1")
        raise fence_error

    def schedule_binding_cleanup(tenant_id: str, app_id: str) -> None:
        del tenant_id, app_id
        events.append("network access cleanup")

    def retry(*, exc: Exception, countdown: int) -> None:
        retry_calls.append((exc, countdown))
        raise retry_error

    monkeypatch.setattr(external_agent_lifecycle, "fence_external_parent", fail_fence)
    with pytest.raises(RuntimeError, match="parent retry scheduled"):
        remove_app_task_module.remove_app_and_related_data_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            retry=retry,
            steps=replace(steps, schedule_binding_cleanup=schedule_binding_cleanup),
        )

    assert retry_calls == [(fence_error, 60)]
    assert events == []


@pytest.mark.parametrize("sqlite_session", [(AppStar,)], indirect=True)
def test_delete_records_skips_a_persistently_failing_record_without_looping(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    stars = [AppStar(tenant_id="tenant-1", app_id="app-1", account_id=f"account-{index}") for index in range(3)]
    sqlite_session.add_all(stars)
    sqlite_session.commit()
    poisoned_id = stars[0].id
    attempts: list[str] = []

    def delete_star(session: Session, star_id: str) -> None:
        attempts.append(star_id)
        if star_id == poisoned_id:
            raise RuntimeError("star row is locked")
        star = session.get(AppStar, star_id)
        assert star is not None
        session.delete(star)

    with pytest.raises(remove_app_task_module.AppCleanupIncompleteError) as raised:
        remove_app_task_module._delete_records(
            "select id from app_stars where app_id=:app_id limit 1000",
            {"app_id": "app-1"},
            delete_star,
            "app star",
            session_maker=sqlite_session_factory,
        )

    assert raised.value.failures == (f"app star {poisoned_id}: star row is locked",)
    # The poisoned record is re-selected by the next batch query but attempted only once.
    assert attempts.count(poisoned_id) == 1
    sqlite_session.expire_all()
    assert [star.id for star in sqlite_session.scalars(select(AppStar))] == [poisoned_id]


class TestDeleteDraftVariablesBatch:
    def test_delete_draft_variables_batch_invalid_batch_size(
        self, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """Test that invalid batch size raises ValueError."""
        app_id = "test-app-id"

        with pytest.raises(ValueError, match="batch_size must be positive"):
            delete_draft_variables_batch(app_id, -1, session_maker=sqlite_session_factory)

        with pytest.raises(ValueError, match="batch_size must be positive"):
            delete_draft_variables_batch(app_id, 0, session_maker=sqlite_session_factory)

    def test_delete_draft_variables_removes_only_the_app_rows(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """The draft-variable step deletes the app's rows and leaves other apps in place."""
        variable = WorkflowDraftVariable.new_node_variable(
            app_id="app-1",
            user_id="account-1",
            node_id="node-1",
            name="value",
            value=StringSegment(value="plain"),
            node_execution_id="execution-1",
        )
        other = WorkflowDraftVariable.new_node_variable(
            app_id="app-2",
            user_id="account-1",
            node_id="node-1",
            name="value",
            value=StringSegment(value="kept"),
            node_execution_id="execution-2",
        )
        sqlite_session.add_all([variable, other])
        sqlite_session.commit()
        variable_id, other_id = variable.id, other.id

        deleted = _delete_draft_variables("app-1", session_maker=sqlite_session_factory)

        assert deleted == 1
        with sqlite_session_factory() as session:
            assert session.get(WorkflowDraftVariable, variable_id) is None
            assert session.get(WorkflowDraftVariable, other_id) is not None


def _seed_variable_file(
    session: Session, *, storage_key: str, app_id: str = "app-1"
) -> tuple[UploadFile, WorkflowDraftVariableFile]:
    """Persist one exclusively owned draft-variable offload pair."""
    upload_file = make_upload_file(tenant_id="tenant-1", key=storage_key)
    variable_file = WorkflowDraftVariableFile(
        tenant_id="tenant-1",
        app_id=app_id,
        user_id="account-1",
        upload_file_id=upload_file.id,
        size=10,
        length=10,
        value_type=SegmentType.STRING,
    )
    session.add_all([upload_file, variable_file])
    session.flush()
    return upload_file, variable_file


class TestDeleteDraftVariableOffloadData:
    """Test the Offload data cleanup functionality."""

    @pytest.mark.parametrize("file_ids", [[], ["", ""]], ids=["empty", "all-blank"])
    def test_delete_draft_variable_offload_data_empty_file_ids(
        self,
        file_ids: list[str],
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """An empty or all-blank file_ids list leaves committed offload rows untouched."""
        upload, variable_file = _seed_variable_file(sqlite_session, storage_key="kept-key")
        sqlite_session.commit()
        upload_id, variable_file_id = upload.id, variable_file.id

        assert _delete_draft_variable_offload_data(file_ids, session_maker=sqlite_session_factory) == 0

        with sqlite_session_factory() as session:
            assert session.get(WorkflowDraftVariableFile, variable_file_id) is not None
            assert session.get(UploadFile, upload_id) is not None

    def test_cleanup_uses_real_sqlite_and_keeps_storage_outside_sessions(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """SQLAlchemy expressions delete matching metadata only after all storage calls succeed."""
        upload_1, variable_file_1 = _seed_variable_file(sqlite_session, storage_key="key-1")
        upload_2, variable_file_2 = _seed_variable_file(sqlite_session, storage_key="key-2")
        live_upload, live_variable_file = _seed_variable_file(sqlite_session, storage_key="key-live", app_id="app-2")
        sqlite_session.commit()
        open_transaction_counts_at_delete: list[int] = []

        with _watch_transactions() as watch:

            class _SessionObservingStorage(_DeleteStorage):
                @override
                def delete(self, key: str) -> None:
                    open_transaction_counts_at_delete.append(watch.open_count)
                    super().delete(key)

            cleanup_storage = _SessionObservingStorage()
            monkeypatch.setattr("extensions.ext_storage.storage", cleanup_storage)

            result = _delete_draft_variable_offload_data(
                [variable_file_1.id, variable_file_1.id, "", variable_file_2.id],
                session_maker=sqlite_session_factory,
            )
            assert watch.begun >= 2

        assert result == 2
        assert sorted(cleanup_storage.deleted) == ["key-1", "key-2"]
        assert open_transaction_counts_at_delete == [0, 0]
        with sqlite_session_factory() as session:
            assert session.get(WorkflowDraftVariableFile, variable_file_1.id) is None
            assert session.get(WorkflowDraftVariableFile, variable_file_2.id) is None
            assert session.get(UploadFile, upload_1.id) is None
            assert session.get(UploadFile, upload_2.id) is None
            assert session.get(WorkflowDraftVariableFile, live_variable_file.id) is not None
            assert session.get(UploadFile, live_upload.id) is not None

    def test_missing_file_ids_are_idempotent_and_preserve_other_rows(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """A retry after metadata cleanup does no work and leaves unrelated evidence intact."""
        live_upload, live_variable_file = _seed_variable_file(sqlite_session, storage_key="key-live")
        sqlite_session.commit()
        cleanup_storage = _DeleteStorage()
        monkeypatch.setattr("extensions.ext_storage.storage", cleanup_storage)

        assert (
            _delete_draft_variable_offload_data(
                ["missing-file-id", "missing-file-id"], session_maker=sqlite_session_factory
            )
            == 0
        )

        assert cleanup_storage.deleted == []
        with sqlite_session_factory() as session:
            assert session.get(WorkflowDraftVariableFile, live_variable_file.id) is not None
            assert session.get(UploadFile, live_upload.id) is not None

    def test_database_failure_propagates(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """A database failure remains visible so the Celery task can retry cleanup."""
        sqlite_session.execute(text("DROP TABLE workflow_draft_variable_files"))
        sqlite_session.commit()

        with pytest.raises(OperationalError):
            _delete_draft_variable_offload_data(["file-1"], session_maker=sqlite_session_factory)

    def test_storage_failure_preserves_owner_rows_and_missing_blob_retry_succeeds(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        app = make_app(app_id="app-1", tenant_id="tenant-1")
        upload = make_upload_file(file_id="upload-1", tenant_id="tenant-1", key="draft/offload.json")
        variable_file = WorkflowDraftVariableFile(
            tenant_id="tenant-1",
            app_id=app.id,
            user_id="account-1",
            upload_file_id=upload.id,
            size=128,
            length=8,
            value_type=SegmentType.STRING,
        )
        variable = WorkflowDraftVariable.new_node_variable(
            app_id=app.id,
            user_id="account-1",
            node_id="node-1",
            name="result",
            value=StringSegment(value="truncated"),
            node_execution_id="execution-1",
            file_id=variable_file.id,
        )
        with sqlite_session_factory.begin() as session:
            session.add_all([app, upload, variable_file, variable])

        cleanup_storage = _DeleteStorage(failures=[RuntimeError("storage unavailable")])
        monkeypatch.setattr("extensions.ext_storage.storage", cleanup_storage)

        with pytest.raises(RuntimeError, match="storage unavailable"):
            delete_draft_variables_batch(app.id, batch_size=10, session_maker=sqlite_session_factory)

        with sqlite_session_factory() as session:
            assert session.get(WorkflowDraftVariable, variable.id) is not None
            assert session.get(WorkflowDraftVariableFile, variable_file.id) is not None
            persisted_upload = session.get(UploadFile, upload.id)
            assert persisted_upload is not None
            assert persisted_upload.key == upload.key

        cleanup_storage.failures.append(FileNotFoundError(upload.key))

        assert delete_draft_variables_batch(app.id, batch_size=10, session_maker=sqlite_session_factory) == 1

        with sqlite_session_factory() as session:
            assert session.get(WorkflowDraftVariable, variable.id) is None
            assert session.get(WorkflowDraftVariableFile, variable_file.id) is None
            assert session.get(UploadFile, upload.id) is None
        assert cleanup_storage.deleted == [upload.key, upload.key]

    def test_one_failing_blob_does_not_block_other_draft_variables(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        app = make_app(app_id="app-1", tenant_id="tenant-1")
        rows: list[tuple[UploadFile, WorkflowDraftVariableFile, WorkflowDraftVariable]] = []
        for index in range(3):
            upload = make_upload_file(file_id=f"upload-{index}", tenant_id="tenant-1", key=f"draft/offload-{index}")
            variable_file = WorkflowDraftVariableFile(
                tenant_id="tenant-1",
                app_id=app.id,
                user_id="account-1",
                upload_file_id=upload.id,
                size=128,
                length=8,
                value_type=SegmentType.STRING,
            )
            variable = WorkflowDraftVariable.new_node_variable(
                app_id=app.id,
                user_id="account-1",
                node_id=f"node-{index}",
                name="result",
                value=StringSegment(value="truncated"),
                node_execution_id=f"execution-{index}",
                file_id=variable_file.id,
            )
            rows.append((upload, variable_file, variable))
        with sqlite_session_factory.begin() as session:
            session.add(app)
            for upload, variable_file, variable in rows:
                session.add_all([upload, variable_file, variable])

        class _PoisonedStorage:
            def __init__(self) -> None:
                self.deleted: list[str] = []

            def delete(self, key: str) -> None:
                self.deleted.append(key)
                if key == "draft/offload-1":
                    raise RuntimeError("storage unavailable")

        cleanup_storage = _PoisonedStorage()
        monkeypatch.setattr("extensions.ext_storage.storage", cleanup_storage)

        # batch_size=1 re-queries after every variable: a retained variable must not be selected forever.
        with pytest.raises(remove_app_task_module.AppCleanupIncompleteError, match="storage unavailable") as raised:
            delete_draft_variables_batch(app.id, batch_size=1, session_maker=sqlite_session_factory)

        poisoned_upload, poisoned_file, poisoned_variable = rows[1]
        assert raised.value.failures == (f"draft variable offload file {poisoned_file.id}: storage unavailable",)
        assert sorted(cleanup_storage.deleted) == ["draft/offload-0", "draft/offload-1", "draft/offload-2"]
        with sqlite_session_factory() as session:
            # The failing blob keeps all three of its rows as retry evidence.
            assert session.get(WorkflowDraftVariable, poisoned_variable.id) is not None
            assert session.get(WorkflowDraftVariableFile, poisoned_file.id) is not None
            assert session.get(UploadFile, poisoned_upload.id) is not None
            for upload, variable_file, variable in (rows[0], rows[2]):
                assert session.get(WorkflowDraftVariable, variable.id) is None
                assert session.get(WorkflowDraftVariableFile, variable_file.id) is None
                assert session.get(UploadFile, upload.id) is None


class TestDeleteDraftVariablesBatchTransactionScope:
    """The batch loop must not hold a transaction while object storage is cleaned up."""

    def test_offload_cleanup_is_called_with_no_session_open(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        variable = WorkflowDraftVariable.new_node_variable(
            app_id="app-1",
            user_id="account-1",
            node_id="node-1",
            name="value",
            value=StringSegment(value="truncated"),
            node_execution_id="execution-1",
            file_id="variable-file-1",
        )
        other = WorkflowDraftVariable.new_node_variable(
            app_id="app-2",
            user_id="account-1",
            node_id="node-1",
            name="value",
            value=StringSegment(value="untouched"),
            node_execution_id="execution-2",
        )
        sqlite_session.add_all([variable, other])
        sqlite_session.commit()
        variable_id, other_id = variable.id, other.id
        cleaned: list[list[str]] = []

        with _watch_transactions() as watch:

            def _record_cleanup(file_ids: list[str], *, session_maker: sessionmaker[Session]) -> int:
                assert session_maker is sqlite_session_factory
                assert watch.begun >= 1
                assert watch.open_count == 0
                cleaned.append(file_ids)
                return len(file_ids)

            total_deleted = delete_draft_variables_batch(
                "app-1",
                batch_size=10,
                session_maker=sqlite_session_factory,
                delete_offload=_record_cleanup,
            )

        assert total_deleted == 1
        assert cleaned == [["variable-file-1"]]
        assert watch.open_count == 0
        sqlite_session.expire_all()
        assert sqlite_session.get(WorkflowDraftVariable, variable_id) is None
        assert sqlite_session.get(WorkflowDraftVariable, other_id) is not None

    def test_rows_without_offloaded_files_skip_cleanup(
        self,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        """A batch whose rows carry no file_id must not invoke the offload cleanup."""
        variable = WorkflowDraftVariable.new_node_variable(
            app_id="app-1",
            user_id="account-1",
            node_id="node-1",
            name="value",
            value=StringSegment(value="plain"),
            node_execution_id="execution-1",
        )
        sqlite_session.add(variable)
        sqlite_session.commit()
        variable_id = variable.id
        cleaned: list[list[str]] = []

        def _record_cleanup(file_ids: list[str], *, session_maker: sessionmaker[Session]) -> int:
            assert session_maker is sqlite_session_factory
            cleaned.append(file_ids)
            return 0

        total_deleted = delete_draft_variables_batch(
            "app-1",
            batch_size=10,
            session_maker=sqlite_session_factory,
            delete_offload=_record_cleanup,
        )

        assert total_deleted == 1
        assert cleaned == []
        sqlite_session.expire_all()
        assert sqlite_session.get(WorkflowDraftVariable, variable_id) is None


class TestDeleteWorkflowArchiveLogs:
    @pytest.mark.parametrize("sqlite_session", [(WorkflowArchiveLog,)], indirect=True)
    def test_delete_app_workflow_archive_logs_removes_only_matching_tenant_and_app(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        tenant_id = "tenant-1"
        app_id = "app-1"

        def _make_archive_log(*, log_tenant_id: str, log_app_id: str) -> WorkflowArchiveLog:
            return WorkflowArchiveLog(
                tenant_id=log_tenant_id,
                app_id=log_app_id,
                workflow_id=str(uuid4()),
                workflow_run_id=str(uuid4()),
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=str(uuid4()),
                log_id=None,
                log_created_at=None,
                log_created_from=None,
                run_version="1",
                run_status=WorkflowExecutionStatus.SUCCEEDED,
                run_triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                run_error=None,
                run_elapsed_time=0,
                run_total_tokens=0,
                run_total_steps=1,
                run_created_at=datetime.now(UTC),
                run_finished_at=datetime.now(UTC),
                run_exceptions_count=0,
                trigger_metadata=None,
            )

        target_log = _make_archive_log(log_tenant_id=tenant_id, log_app_id=app_id)
        other_tenant_log = _make_archive_log(log_tenant_id="tenant-2", log_app_id=app_id)
        other_app_log = _make_archive_log(log_tenant_id=tenant_id, log_app_id="app-2")
        sqlite_session.add_all([target_log, other_tenant_log, other_app_log])
        sqlite_session.commit()

        _delete_app_workflow_archive_logs(tenant_id, app_id, session_maker=sqlite_session_factory)

        sqlite_session.expunge_all()
        assert sqlite_session.get(WorkflowArchiveLog, target_log.id) is None
        assert sqlite_session.get(WorkflowArchiveLog, other_tenant_log.id) is not None
        assert sqlite_session.get(WorkflowArchiveLog, other_app_log.id) is not None


class TestDeleteAppStars:
    @pytest.mark.parametrize("sqlite_session", [(AppStar,)], indirect=True)
    def test_delete_app_stars_removes_only_matching_tenant_and_app(
        self, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        tenant_id = "tenant-1"
        app_id = "app-1"

        target_star = AppStar(tenant_id=tenant_id, app_id=app_id, account_id=str(uuid4()))
        other_tenant_star = AppStar(tenant_id="tenant-2", app_id=app_id, account_id=str(uuid4()))
        other_app_star = AppStar(tenant_id=tenant_id, app_id="app-2", account_id=str(uuid4()))
        sqlite_session.add_all([target_star, other_tenant_star, other_app_star])
        sqlite_session.commit()

        _delete_app_stars(tenant_id, app_id, session_maker=sqlite_session_factory)

        sqlite_session.expunge_all()
        assert sqlite_session.get(AppStar, target_star.id) is None
        assert sqlite_session.get(AppStar, other_tenant_star.id) is not None
        assert sqlite_session.get(AppStar, other_app_star.id) is not None


def test_personal_webapp_cleanup_keeps_other_tenants_and_apps(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    tenant_id, app_id, account_id = str(uuid4()), str(uuid4()), str(uuid4())
    states = [
        AccountWebApp(tenant_id=tenant_id, app_id=app_id, account_id=account_id),
        AccountWebApp(tenant_id=tenant_id, app_id=app_id, account_id=str(uuid4())),
        AccountWebApp(tenant_id=str(uuid4()), app_id=app_id, account_id=account_id),
        AccountWebApp(tenant_id=tenant_id, app_id=str(uuid4()), account_id=account_id),
    ]
    sqlite_session.add_all(states)
    sqlite_session.commit()

    _delete_account_webapps(tenant_id, app_id, session_maker=sqlite_session_factory)

    sqlite_session.expunge_all()
    assert sqlite_session.get(AccountWebApp, states[0].id) is None
    assert sqlite_session.get(AccountWebApp, states[1].id) is None
    assert sqlite_session.get(AccountWebApp, states[2].id) is not None
    assert sqlite_session.get(AccountWebApp, states[3].id) is not None


class TestDeleteArchivedWorkflowRunFiles:
    @patch("tasks.remove_app_and_related_data_task.get_archive_storage")
    def test_delete_archived_workflow_run_files_not_configured(
        self, mock_get_storage: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        mock_get_storage.side_effect = ArchiveStorageNotConfiguredError("missing config")

        with (
            caplog.at_level(logging.ERROR, logger="tasks.remove_app_and_related_data_task"),
            pytest.raises(ArchiveStorageNotConfiguredError, match="missing config"),
        ):
            _delete_archived_workflow_run_files("tenant-1", "app-1")

        assert caplog.text.count("Archive storage not configured") == 1

    @patch("tasks.remove_app_and_related_data_task.get_archive_storage")
    def test_delete_archived_workflow_run_files_list_failure(
        self, mock_get_storage: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        storage = _ArchiveStorage(list_failure=Exception("list failed"))
        mock_get_storage.return_value = storage

        with (
            caplog.at_level(logging.ERROR, logger="tasks.remove_app_and_related_data_task"),
            pytest.raises(Exception, match="list failed"),
        ):
            _delete_archived_workflow_run_files("tenant-1", "app-1")

        assert storage.listed == ["tenant-1/app_id=app-1/"]
        assert storage.deleted == []
        assert "Failed to list archive files for app app-1" in caplog.text

    @patch("tasks.remove_app_and_related_data_task.get_archive_storage")
    def test_delete_archived_workflow_run_files_propagates_partial_delete_failure(
        self, mock_get_storage: MagicMock
    ) -> None:
        storage = _ArchiveStorage(
            keys=["key-1", "key-2"],
            delete_failures=[None, RuntimeError("archive delete failed")],
        )
        mock_get_storage.return_value = storage

        with pytest.raises(RuntimeError, match="archive delete failed"):
            _delete_archived_workflow_run_files("tenant-1", "app-1")

        assert storage.deleted == ["key-1", "key-2"]

    @patch("tasks.remove_app_and_related_data_task.get_archive_storage")
    def test_delete_archived_workflow_run_files_continues_after_a_failed_object(
        self, mock_get_storage: MagicMock
    ) -> None:
        storage = _ArchiveStorage(
            keys=["key-1", "key-2", "key-3"],
            delete_failures=[RuntimeError("archive delete failed"), None, None],
        )
        mock_get_storage.return_value = storage

        with pytest.raises(remove_app_task_module.AppCleanupIncompleteError) as raised:
            _delete_archived_workflow_run_files("tenant-1", "app-1")

        assert storage.deleted == ["key-1", "key-2", "key-3"]
        assert raised.value.failures == ("archive object key-1: archive delete failed",)

    @patch("tasks.remove_app_and_related_data_task.get_archive_storage")
    def test_delete_archived_workflow_run_files_success(
        self, mock_get_storage: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        storage = _ArchiveStorage(keys=["key-1", "key-2"])
        mock_get_storage.return_value = storage

        with caplog.at_level(logging.INFO, logger="tasks.remove_app_and_related_data_task"):
            _delete_archived_workflow_run_files("tenant-1", "app-1")

        assert storage.listed == ["tenant-1/app_id=app-1/"]
        assert storage.deleted == ["key-1", "key-2"]
        assert "Deleted 2 archive objects for app app-1" in caplog.text
