import logging
import sys
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from types import ModuleType
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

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
    _delete_app_workflow_node_executions,
    _delete_app_workflow_runs,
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
    other_cleanup_names = (
        "cleanup_app_storage",
        "_delete_app_model_configs",
        "_delete_app_site",
        "_delete_app_mcp_servers",
        "_delete_app_api_tokens",
        "_delete_installed_apps",
        "_delete_app_stars",
        "_delete_account_webapps",
        "_delete_recommended_apps",
        "_delete_app_annotation_data",
        "_delete_app_dataset_joins",
        "_delete_app_workflow_runs",
        "_delete_app_workflow_node_executions",
        "_delete_app_workflow_app_logs",
        "_delete_app_conversations",
        "_delete_app_messages",
        "_delete_workflow_tool_providers",
        "_delete_app_tag_bindings",
        "_delete_end_users",
        "_delete_trace_app_configs",
        "_delete_conversation_variables",
        "_delete_draft_variables",
        "_delete_app_triggers",
        "_delete_workflow_plugin_triggers",
        "_delete_workflow_webhook_triggers",
        "_delete_workflow_schedule_plans",
        "_delete_workflow_trigger_logs",
    )
    for name in other_cleanup_names:
        monkeypatch.setattr(remove_app_task_module, name, lambda *_args, **_kwargs: None)

    def delete_bindings(tenant_id: str, app_id: str) -> None:
        assert (tenant_id, app_id) == ("tenant-1", "app-1")
        events.append("bindings")

    def delete_workflows(tenant_id: str, app_id: str) -> None:
        assert (tenant_id, app_id) == ("tenant-1", "app-1")
        events.append("workflows")

    monkeypatch.setattr(remove_app_task_module, "_delete_workflow_agent_node_bindings", delete_bindings)
    monkeypatch.setattr(remove_app_task_module, "_delete_app_workflows", delete_workflows)
    monkeypatch.setattr(
        remove_app_task_module,
        "_delete_app_workflow_node_executions",
        lambda *_args, **_kwargs: events.append("executions"),
    )
    monkeypatch.setattr(
        remove_app_task_module,
        "_delete_app_workflow_runs",
        lambda *_args, **_kwargs: events.append("runs"),
    )

    remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")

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
    monkeypatch.setattr(remove_app_task_module, "cleanup_app_storage", lambda *_args: None)
    for name in tuple(vars(remove_app_task_module)):
        if name.startswith("_delete_") and name not in {
            "_delete_app_workflow_node_executions",
            "_delete_app_workflow_runs",
        }:
            monkeypatch.setattr(remove_app_task_module, name, lambda *_args, **_kwargs: None)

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

    remove_app_task_module.remove_app_and_related_data_task.run(tenant_id=tenant_id, app_id=app_id)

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


def test_binding_cleanup_uses_celery_retry_when_no_stand_in_is_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Omitting retry leaves Celery's self.retry to reschedule the binding cleanup."""
    upstream_error = NetworkAccessGroupUpstreamError(unavailable=False)
    network_access_groups = _NetworkAccessGroups(failure=upstream_error)
    application_services = _ApplicationServices(network_access_groups=network_access_groups)
    application_services_module = ModuleType("extensions.ext_application_services")
    setattr(application_services_module, "application_services", lambda: application_services)  # noqa: B010
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    with (
        patch.dict(sys.modules, {"extensions.ext_application_services": application_services_module}),
        pytest.raises(NetworkAccessGroupUpstreamError, match="control plane request failed"),
    ):
        remove_app_task_module.cleanup_app_network_access_group_binding_task.run(tenant_id="tenant-1", app_id="app-1")


def test_retry_stand_in_that_returns_is_a_programming_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stand-in that returns normally must not be treated as a finished cleanup."""
    upstream_error = NetworkAccessGroupUpstreamError(unavailable=False)
    network_access_groups = _NetworkAccessGroups(failure=upstream_error)
    application_services = _ApplicationServices(network_access_groups=network_access_groups)
    application_services_module = ModuleType("extensions.ext_application_services")
    setattr(application_services_module, "application_services", lambda: application_services)  # noqa: B010
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    def retry(*, exc: Exception, countdown: int) -> None:
        del exc, countdown

    with (
        patch.dict(sys.modules, {"extensions.ext_application_services": application_services_module}),
        pytest.raises(RuntimeError, match="retry stand-in must raise"),
    ):
        remove_app_task_module.cleanup_app_network_access_group_binding_task.run(
            tenant_id="tenant-1", app_id="app-1", retry=retry
        )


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
    # Keep the production task, lease and model-config batch helper real while
    # isolating unrelated cleanup owners from this database-failure regression.
    monkeypatch.setattr(remove_app_task_module, "cleanup_app_storage", lambda *_args: None)
    for name in tuple(vars(remove_app_task_module)):
        if name.startswith("_delete_") and name not in {"_delete_records", "_delete_app_model_configs"}:
            monkeypatch.setattr(remove_app_task_module, name, lambda *_args, **_kwargs: None)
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
            remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")
    finally:
        event.remove(engine, "before_cursor_execute", fail_model_config_delete)

    # Only the failing record survives: the other record is still deleted in the
    # same attempt whether it was selected before or after the failure.
    with sqlite_session_factory() as session:
        assert (
            session.scalar(select(func.count()).select_from(AppModelConfig).where(AppModelConfig.app_id == "app-1"))
            == 1
        )

    remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")

    with sqlite_session_factory() as session:
        assert (
            session.scalar(select(func.count()).select_from(AppModelConfig).where(AppModelConfig.app_id == "app-1"))
            == 0
        )
        assert (
            session.scalar(select(func.count()).select_from(AppModelConfig).where(AppModelConfig.app_id == "other-app"))
            == 1
        )


def _isolate_cleanup_steps(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    """Replace every cleanup owner with a recorder so only step orchestration is exercised."""

    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    for name in tuple(vars(remove_app_task_module)):
        if (name.startswith("_delete_") and name != "_delete_records") or name in {
            "cleanup_app_storage",
            "cleanup_app_uploads",
        }:

            def record(*_args: object, _name: str = name, **_kwargs: object) -> None:
                events.append(_name)

            monkeypatch.setattr(remove_app_task_module, name, record)


def test_app_cleanup_runs_every_later_step_after_one_step_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    _isolate_cleanup_steps(monkeypatch, events)

    def fail_site(*_args: object) -> None:
        events.append("_delete_app_site")
        raise RuntimeError("site row is locked")

    def fail_triggers(*_args: object) -> None:
        events.append("_delete_app_triggers")
        raise RuntimeError("trigger row is locked")

    monkeypatch.setattr(remove_app_task_module, "_delete_app_site", fail_site)
    monkeypatch.setattr(remove_app_task_module, "_delete_app_triggers", fail_triggers)

    with pytest.raises(remove_app_task_module.AppCleanupIncompleteError) as raised:
        remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")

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
    _isolate_cleanup_steps(monkeypatch, events)

    def fail_storage(*_args: object) -> None:
        raise RuntimeError("object storage unavailable")

    monkeypatch.setattr(remove_app_task_module, "cleanup_app_storage", fail_storage)

    with pytest.raises(remove_app_task_module.AppCleanupIncompleteError, match="object storage unavailable"):
        remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")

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
    _isolate_cleanup_steps(monkeypatch, events)

    def fail_messages(*_args: object) -> None:
        raise RuntimeError("message row is locked")

    monkeypatch.setattr(remove_app_task_module, "_delete_app_messages", fail_messages)
    retry_error = RuntimeError("retry scheduled")
    retry_calls: list[tuple[Exception, int]] = []

    def retry(*, exc: Exception, countdown: int) -> None:
        retry_calls.append((exc, countdown))
        raise retry_error

    with pytest.raises(RuntimeError, match="retry scheduled"):
        remove_app_task_module.remove_app_and_related_data_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            retry=retry,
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
    _isolate_cleanup_steps(monkeypatch, events)

    def schedule_binding_cleanup(tenant_id: str, app_id: str) -> None:
        assert external_fence_calls == [(tenant_id, ExternalDeletionKind.APP, app_id)]
        events.append("network access cleanup")

    monkeypatch.setattr(
        remove_app_task_module, "_schedule_app_network_access_group_binding_cleanup", schedule_binding_cleanup
    )

    remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")

    assert events[:2] == ["network access cleanup", "cleanup_app_storage"]
    assert events[-2:] == ["cleanup_app_uploads", "_delete_end_users"]


def test_parent_retries_without_cleanup_when_external_fence_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed deletion fence preserves all evidence for the retry."""
    events: list[str] = []
    _isolate_cleanup_steps(monkeypatch, events)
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

    with pytest.raises(RuntimeError, match="parent retry scheduled"):
        remove_app_task_module.remove_app_and_related_data_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            retry=retry,
            schedule_binding_cleanup=schedule_binding_cleanup,
            fence_external_parent=fail_fence,
        )

    assert retry_calls == [(fence_error, 60)]
    assert events == []


def test_parent_uses_celery_retry_when_no_stand_in_is_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Omitting retry leaves Celery's self.retry to reschedule a failed fence."""
    _isolate_cleanup_steps(monkeypatch, [])
    fence_error = RuntimeError("external fence unavailable")

    def fail_fence(tenant_id: str, kind: ExternalDeletionKind, owner_id: str) -> None:
        del tenant_id, kind, owner_id
        raise fence_error

    with pytest.raises(RuntimeError, match="external fence unavailable"):
        remove_app_task_module.remove_app_and_related_data_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
            fence_external_parent=fail_fence,
        )


@pytest.mark.parametrize("sqlite_session", [(AppStar,)], indirect=True)
def test_delete_records_skips_a_persistently_failing_record_without_looping(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    stars = [AppStar(tenant_id="tenant-1", app_id="app-1", account_id=f"account-{index}") for index in range(3)]
    sqlite_session.add_all(stars)
    sqlite_session.commit()
    poisoned_id = stars[0].id
    monkeypatch.setattr(remove_app_task_module.session_factory, "create_session", sqlite_session_factory)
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
        )

    assert raised.value.failures == (f"app star {poisoned_id}: star row is locked",)
    # The poisoned record is re-selected by the next batch query but attempted only once.
    assert attempts.count(poisoned_id) == 1
    sqlite_session.expire_all()
    assert [star.id for star in sqlite_session.scalars(select(AppStar))] == [poisoned_id]


class TestDeleteDraftVariablesBatch:
    def test_delete_draft_variables_batch_invalid_batch_size(self) -> None:
        """Test that invalid batch size raises ValueError."""
        app_id = "test-app-id"

        with pytest.raises(ValueError, match="batch_size must be positive"):
            delete_draft_variables_batch(app_id, -1)

        with pytest.raises(ValueError, match="batch_size must be positive"):
            delete_draft_variables_batch(app_id, 0)

    @patch("tasks.remove_app_and_related_data_task.delete_draft_variables_batch")
    def test_delete_draft_variables_calls_batch_function(self, mock_batch_delete: MagicMock) -> None:
        """Test that _delete_draft_variables calls the batch function correctly."""
        app_id = "test-app-id"
        expected_return = 42
        mock_batch_delete.return_value = expected_return

        result = _delete_draft_variables(app_id)

        assert result == expected_return
        mock_batch_delete.assert_called_once_with(app_id, batch_size=1000)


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

    def test_delete_draft_variable_offload_data_empty_file_ids(self) -> None:
        """An empty file_ids list must not open a session or touch object storage."""
        with (
            patch("tasks.remove_app_and_related_data_task.session_factory") as mock_session_factory,
            patch("extensions.ext_storage.storage") as mock_storage,
        ):
            result = _delete_draft_variable_offload_data([])

        assert result == 0
        mock_session_factory.create_session.assert_not_called()
        mock_storage.delete.assert_not_called()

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
        open_sessions: list[Session] = []
        open_session_counts_at_delete: list[int] = []

        @contextmanager
        def tracked_session() -> Generator[Session]:
            with sqlite_session_factory() as session:
                open_sessions.append(session)
                try:
                    yield session
                finally:
                    open_sessions.remove(session)

        cleanup_storage = MagicMock()
        cleanup_storage.delete.side_effect = lambda _key: open_session_counts_at_delete.append(len(open_sessions))
        monkeypatch.setattr(remove_app_task_module.session_factory, "create_session", tracked_session)
        monkeypatch.setattr("extensions.ext_storage.storage", cleanup_storage)

        result = _delete_draft_variable_offload_data([variable_file_1.id, variable_file_1.id, "", variable_file_2.id])

        assert result == 2
        assert sorted(call.args[0] for call in cleanup_storage.delete.call_args_list) == ["key-1", "key-2"]
        assert open_session_counts_at_delete == [0, 0]
        assert not open_sessions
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
        cleanup_storage = MagicMock()
        monkeypatch.setattr("extensions.ext_storage.storage", cleanup_storage)

        assert _delete_draft_variable_offload_data(["missing-file-id", "missing-file-id"]) == 0

        cleanup_storage.delete.assert_not_called()
        with sqlite_session_factory() as session:
            assert session.get(WorkflowDraftVariableFile, live_variable_file.id) is not None
            assert session.get(UploadFile, live_upload.id) is not None

    def test_database_failure_propagates(self, sqlite_session: Session) -> None:
        """A database failure remains visible so the Celery task can retry cleanup."""
        sqlite_session.execute(text("DROP TABLE workflow_draft_variable_files"))
        sqlite_session.commit()

        with pytest.raises(OperationalError):
            _delete_draft_variable_offload_data(["file-1"])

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

        monkeypatch.setattr(remove_app_task_module.session_factory, "create_session", sqlite_session_factory)
        cleanup_storage = _DeleteStorage(failures=[RuntimeError("storage unavailable")])
        monkeypatch.setattr("extensions.ext_storage.storage", cleanup_storage)

        with pytest.raises(RuntimeError, match="storage unavailable"):
            delete_draft_variables_batch(app.id, batch_size=10)

        with sqlite_session_factory() as session:
            assert session.get(WorkflowDraftVariable, variable.id) is not None
            assert session.get(WorkflowDraftVariableFile, variable_file.id) is not None
            persisted_upload = session.get(UploadFile, upload.id)
            assert persisted_upload is not None
            assert persisted_upload.key == upload.key

        cleanup_storage.failures.append(FileNotFoundError(upload.key))

        assert delete_draft_variables_batch(app.id, batch_size=10) == 1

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
        monkeypatch.setattr(remove_app_task_module.session_factory, "create_session", sqlite_session_factory)
        monkeypatch.setattr("extensions.ext_storage.storage", cleanup_storage)

        # batch_size=1 re-queries after every variable: a retained variable must not be selected forever.
        with pytest.raises(remove_app_task_module.AppCleanupIncompleteError, match="storage unavailable") as raised:
            delete_draft_variables_batch(app.id, batch_size=1)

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
        monkeypatch: pytest.MonkeyPatch,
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
        open_sessions: list[Session] = []

        @contextmanager
        def tracked_session() -> Generator[Session]:
            with sqlite_session_factory() as session:
                open_sessions.append(session)
                try:
                    yield session
                finally:
                    open_sessions.remove(session)

        cleaned: list[list[str]] = []

        def _record_cleanup(file_ids: list[str]) -> int:
            assert not open_sessions
            cleaned.append(file_ids)
            return len(file_ids)

        monkeypatch.setattr(remove_app_task_module.session_factory, "create_session", tracked_session)
        monkeypatch.setattr(remove_app_task_module, "_delete_draft_variable_offload_data", _record_cleanup)

        total_deleted = delete_draft_variables_batch("app-1", batch_size=10)

        assert total_deleted == 1
        assert cleaned == [["variable-file-1"]]
        assert not open_sessions
        sqlite_session.expire_all()
        assert sqlite_session.get(WorkflowDraftVariable, variable_id) is None
        assert sqlite_session.get(WorkflowDraftVariable, other_id) is not None

    def test_rows_without_offloaded_files_skip_cleanup(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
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
        cleanup = MagicMock(return_value=0)

        monkeypatch.setattr(remove_app_task_module, "_delete_draft_variable_offload_data", cleanup)

        total_deleted = delete_draft_variables_batch("app-1", batch_size=10)

        assert total_deleted == 1
        cleanup.assert_not_called()
        sqlite_session.expire_all()
        assert sqlite_session.get(WorkflowDraftVariable, variable_id) is None


class TestDeleteWorkflowArchiveLogs:
    @pytest.mark.parametrize("sqlite_session", [(WorkflowArchiveLog,)], indirect=True)
    def test_delete_app_workflow_archive_logs_removes_only_matching_tenant_and_app(
        self, sqlite_session: Session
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

        _delete_app_workflow_archive_logs(tenant_id, app_id)

        sqlite_session.expunge_all()
        assert sqlite_session.get(WorkflowArchiveLog, target_log.id) is None
        assert sqlite_session.get(WorkflowArchiveLog, other_tenant_log.id) is not None
        assert sqlite_session.get(WorkflowArchiveLog, other_app_log.id) is not None


class TestDeleteAppStars:
    @pytest.mark.parametrize("sqlite_session", [(AppStar,)], indirect=True)
    def test_delete_app_stars_removes_only_matching_tenant_and_app(self, sqlite_session: Session) -> None:
        tenant_id = "tenant-1"
        app_id = "app-1"

        target_star = AppStar(tenant_id=tenant_id, app_id=app_id, account_id=str(uuid4()))
        other_tenant_star = AppStar(tenant_id="tenant-2", app_id=app_id, account_id=str(uuid4()))
        other_app_star = AppStar(tenant_id=tenant_id, app_id="app-2", account_id=str(uuid4()))
        sqlite_session.add_all([target_star, other_tenant_star, other_app_star])
        sqlite_session.commit()

        _delete_app_stars(tenant_id, app_id)

        sqlite_session.expunge_all()
        assert sqlite_session.get(AppStar, target_star.id) is None
        assert sqlite_session.get(AppStar, other_tenant_star.id) is not None
        assert sqlite_session.get(AppStar, other_app_star.id) is not None


def test_personal_webapp_cleanup_keeps_other_tenants_and_apps(sqlite_session: Session) -> None:
    tenant_id, app_id, account_id = str(uuid4()), str(uuid4()), str(uuid4())
    states = [
        AccountWebApp(tenant_id=tenant_id, app_id=app_id, account_id=account_id),
        AccountWebApp(tenant_id=tenant_id, app_id=app_id, account_id=str(uuid4())),
        AccountWebApp(tenant_id=str(uuid4()), app_id=app_id, account_id=account_id),
        AccountWebApp(tenant_id=tenant_id, app_id=str(uuid4()), account_id=account_id),
    ]
    sqlite_session.add_all(states)
    sqlite_session.commit()

    _delete_account_webapps(tenant_id, app_id)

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


def test_delete_app_workflow_cleanup_helpers_delete_only_the_requested_app(
    caplog: pytest.LogCaptureFixture,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    tenant_id = "tenant-1"
    app_id = "app-1"
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                WorkflowRun(
                    id="run-app-1",
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow_id="workflow-1",
                    type=WorkflowType.WORKFLOW,
                    triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                    version="1",
                    graph="{}",
                    inputs="{}",
                    status=WorkflowExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account-1",
                ),
                WorkflowRun(
                    id="run-app-2",
                    tenant_id=tenant_id,
                    app_id="app-2",
                    workflow_id="workflow-2",
                    type=WorkflowType.WORKFLOW,
                    triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
                    version="1",
                    graph="{}",
                    inputs="{}",
                    status=WorkflowExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account-1",
                ),
                WorkflowNodeExecutionModel(
                    id="execution-app-1",
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow_id="workflow-1",
                    workflow_run_id="run-app-1",
                    node_id="start",
                    node_type="start",
                    title="Start",
                    index=1,
                    triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account-1",
                    process_data=None,
                ),
                WorkflowNodeExecutionModel(
                    id="execution-app-2",
                    tenant_id=tenant_id,
                    app_id="app-2",
                    workflow_id="workflow-2",
                    workflow_run_id="run-app-2",
                    node_id="start",
                    node_type="start",
                    title="Start",
                    index=1,
                    triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account-1",
                    process_data=None,
                ),
            ]
        )

    with caplog.at_level(logging.INFO, logger="tasks.remove_app_and_related_data_task"):
        _delete_app_workflow_runs(tenant_id, app_id, session_maker=sqlite_session_factory)
        _delete_app_workflow_node_executions(tenant_id, app_id, session_maker=sqlite_session_factory)

    with sqlite_session_factory() as session:
        assert session.get(WorkflowRun, "run-app-1") is None
        assert session.get(WorkflowRun, "run-app-2") is not None
        assert session.get(WorkflowNodeExecutionModel, "execution-app-1") is None
        assert session.get(WorkflowNodeExecutionModel, "execution-app-2") is not None
    assert "Deleted 1 workflow runs for app app-1" in caplog.text
    assert "Deleted 1 workflow node executions for app app-1" in caplog.text
