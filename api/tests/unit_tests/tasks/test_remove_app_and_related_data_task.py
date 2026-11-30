import logging
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import MagicMock, call, patch
from uuid import uuid4

import pytest
from pytest_mock import MockerFixture
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import tasks.remove_app_and_related_data_task as remove_app_task_module
from enums import DeploymentEdition
from extensions.ext_application_services import ApplicationServices
from extensions.storage.storage_type import StorageType
from graphon.enums import WorkflowExecutionStatus
from graphon.variables import SegmentType
from graphon.variables.segments import StringSegment
from libs.archive_storage import ArchiveStorageNotConfiguredError
from models import AccountWebApp, AppStar
from models.agent import WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.dify_builder import DifyBuilderExecutionRequest, DifyBuilderRealCallConsent
from models.end_user_connection import AppConnection, EndUserConnection, SessionConnection
from models.enums import CreatorUserRole, WorkflowRunTriggeredFrom
from models.model import UploadFile
from models.workflow import WorkflowArchiveLog, WorkflowDraftVariable, WorkflowDraftVariableFile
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
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture, sqlite_session: Session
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
        mocker.patch.object(remove_app_task_module, name)

    delete_bindings = mocker.patch.object(
        remove_app_task_module,
        "_delete_workflow_agent_node_bindings",
        side_effect=lambda *_args: events.append("bindings"),
    )
    delete_workflows = mocker.patch.object(
        remove_app_task_module, "_delete_app_workflows", side_effect=lambda *_args: events.append("workflows")
    )
    delete_execution_requests = mocker.patch.object(
        remove_app_task_module,
        "_delete_builder_execution_requests",
        side_effect=lambda *_args: events.append("execution_requests"),
    )
    delete_consents = mocker.patch.object(
        remove_app_task_module,
        "_delete_builder_real_call_consents",
        side_effect=lambda *_args: events.append("consents"),
    )
    monkeypatch.setattr(
        remove_app_task_module, "_delete_app_workflow_node_executions", lambda *_args: events.append("executions")
    )
    monkeypatch.setattr(remove_app_task_module, "_delete_app_workflow_runs", lambda *_args: events.append("runs"))

    remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")

    # Consents reference their execution sidecar, so they go first; workflows last.
    assert events == ["consents", "execution_requests", "bindings", "workflows", "executions", "runs"]
    delete_consents.assert_called_once_with("tenant-1", "app-1")
    delete_execution_requests.assert_called_once_with("tenant-1", "app-1")
    delete_bindings.assert_called_once_with("tenant-1", "app-1")
    delete_workflows.assert_called_once_with("tenant-1", "app-1")
    assert all(sqlite_session.get(type(selection), selection.id) is None for selection in selections)
    assert sqlite_session.get(EndUserConnection, connection.id) == connection


def test_builder_execution_request_cleanup_is_scoped_idempotent_and_batched(sqlite_session: Session) -> None:
    def request(tenant_id: str, app_id: str, state: str) -> DifyBuilderExecutionRequest:
        return DifyBuilderExecutionRequest(
            id=str(uuid4()),
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id="workflow",
            actor_id="actor",
            session_id="session",
            test_input_id="test-input",
            context={},
            context_digest="a" * 64,
            state=state,
            observations=[],
        )

    targets = [request("tenant-1", "app-1", ("prepared", "running", "sealed")[i % 3]) for i in range(1001)]
    other_app = request("tenant-1", "app-2", "running")
    other_tenant = request("tenant-2", "app-1", "sealed")
    sqlite_session.add_all([*targets, other_app, other_tenant])
    sqlite_session.commit()
    kept_ids = {other_app.id, other_tenant.id}

    remove_app_task_module._delete_builder_execution_requests("tenant-1", "app-1")
    sqlite_session.expire_all()
    assert set(sqlite_session.scalars(select(DifyBuilderExecutionRequest.id))) == kept_ids
    remove_app_task_module._delete_builder_execution_requests("tenant-1", "app-1")
    sqlite_session.expire_all()
    assert set(sqlite_session.scalars(select(DifyBuilderExecutionRequest.id))) == kept_ids


def test_builder_real_call_consent_cleanup_is_scoped_idempotent_and_batched(sqlite_session: Session) -> None:
    """Synthetic rows only: proves tenant+app scope, >1000-row batching and repeat safety."""
    tenants = {name: str(uuid4()) for name in ("tenant-1", "tenant-2")}
    apps = {name: str(uuid4()) for name in ("app-1", "app-2")}

    def consent(tenant: str, app: str, index: int, state: str) -> DifyBuilderRealCallConsent:
        digest = "0" * 64
        return DifyBuilderRealCallConsent(
            id=str(uuid4()),
            tenant_id=tenants[tenant],
            app_id=apps[app],
            workflow_id=str(uuid4()),
            actor_id=str(uuid4()),
            session_id=str(uuid4()),
            prepared_commit_id=str(uuid4()),
            test_input_id=str(uuid4()),
            prepared_version=1,
            binding={},
            scope_digest=digest,
            disclosure={},
            disclosure_digest=digest,
            expires_at=datetime(2026, 10, 11),
            state=state,
            prepare_key=f"prepare-{index}",
            prepare_body_digest=digest,
            prepare_receipt={},
            refresh_count=0,
            business_count=0,
            initial_credential_revision=digest,
            oauth_client_revision=digest,
        )

    states = ("prepared", "confirmed", "declined", "unknown")
    targets = [consent("tenant-1", "app-1", i, states[i % 4]) for i in range(1001)]
    other_app = consent("tenant-1", "app-2", 0, "unknown")
    other_tenant = consent("tenant-2", "app-1", 0, "prepared")
    sqlite_session.add_all([*targets, other_app, other_tenant])
    sqlite_session.commit()
    kept_ids = {other_app.id, other_tenant.id}

    remove_app_task_module._delete_builder_real_call_consents(tenants["tenant-1"], apps["app-1"])
    sqlite_session.expire_all()
    assert set(sqlite_session.scalars(select(DifyBuilderRealCallConsent.id))) == kept_ids
    remove_app_task_module._delete_builder_real_call_consents(tenants["tenant-1"], apps["app-1"])
    sqlite_session.expire_all()
    assert set(sqlite_session.scalars(select(DifyBuilderRealCallConsent.id))) == kept_ids


def test_cloud_app_cleanup_schedules_independent_binding_cleanup(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    apply_async = mocker.patch.object(
        remove_app_task_module.cleanup_app_network_access_group_binding_task,
        "apply_async",
    )

    remove_app_task_module._schedule_app_network_access_group_binding_cleanup("tenant-1", "app-1")

    apply_async.assert_called_once_with(
        kwargs={"tenant_id": "tenant-1", "app_id": "app-1"},
        countdown=10,
    )


def test_community_app_cleanup_does_not_schedule_binding_cleanup(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    apply_async = mocker.patch.object(
        remove_app_task_module.cleanup_app_network_access_group_binding_task,
        "apply_async",
    )

    remove_app_task_module._schedule_app_network_access_group_binding_cleanup("tenant-1", "app-1")

    apply_async.assert_not_called()


def test_independent_binding_cleanup_task_succeeds(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture, account_application_services: ApplicationServices
) -> None:
    cleanup_binding = mocker.patch.object(
        account_application_services.network_access_groups, "cleanup_app_binding", return_value=True
    )
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    with patch(
        "extensions.ext_application_services.application_services",
        return_value=account_application_services,
    ):
        remove_app_task_module.cleanup_app_network_access_group_binding_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
        )

    cleanup_binding.assert_called_once_with(workspace_id="tenant-1", app_id="app-1")
    assert remove_app_task_module.cleanup_app_network_access_group_binding_task.max_retries == 24


def test_independent_binding_cleanup_task_retries_with_exponential_backoff(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    account_application_services: ApplicationServices,
) -> None:
    upstream_error = NetworkAccessGroupUpstreamError(unavailable=False)
    retry_error = RuntimeError("retry scheduled")
    mocker.patch.object(
        account_application_services.network_access_groups, "cleanup_app_binding", side_effect=upstream_error
    )
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    retry = mocker.patch.object(
        remove_app_task_module.cleanup_app_network_access_group_binding_task, "retry", side_effect=retry_error
    )

    with (
        patch(
            "extensions.ext_application_services.application_services",
            return_value=account_application_services,
        ),
        pytest.raises(RuntimeError, match="retry scheduled"),
    ):
        remove_app_task_module.cleanup_app_network_access_group_binding_task.run(
            tenant_id="tenant-1",
            app_id="app-1",
        )

    retry.assert_called_once_with(exc=upstream_error, countdown=15)
    assert remove_app_task_module._network_access_binding_cleanup_retry_delay(5) == 480
    assert remove_app_task_module._network_access_binding_cleanup_retry_delay(6) == 600
    assert remove_app_task_module._network_access_binding_cleanup_retry_delay(24) == 600


def test_parent_local_cleanup_failure_happens_after_binding_cleanup_is_scheduled(
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
) -> None:
    local_error = RuntimeError("local cleanup failed")
    retry_error = RuntimeError("parent retry scheduled")
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    apply_async = mocker.patch.object(
        remove_app_task_module.cleanup_app_network_access_group_binding_task,
        "apply_async",
    )
    mocker.patch.object(remove_app_task_module, "_delete_app_model_configs", side_effect=local_error)
    retry = mocker.patch.object(
        remove_app_task_module.remove_app_and_related_data_task, "retry", side_effect=retry_error
    )

    with pytest.raises(RuntimeError, match="parent retry scheduled"):
        remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")

    apply_async.assert_called_once_with(
        kwargs={"tenant_id": "tenant-1", "app_id": "app-1"},
        countdown=10,
    )
    retry.assert_called_once_with(exc=local_error, countdown=60)


def test_parent_retries_before_local_cleanup_when_binding_schedule_fails(
    monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    broker_error = RuntimeError("broker unavailable")
    retry_error = RuntimeError("parent retry scheduled")
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    mocker.patch.object(
        remove_app_task_module.cleanup_app_network_access_group_binding_task,
        "apply_async",
        side_effect=broker_error,
    )
    first_local_cleanup = mocker.patch.object(remove_app_task_module, "_delete_app_model_configs")
    retry = mocker.patch.object(
        remove_app_task_module.remove_app_and_related_data_task, "retry", side_effect=retry_error
    )

    with pytest.raises(RuntimeError, match="parent retry scheduled"):
        remove_app_task_module.remove_app_and_related_data_task.run(tenant_id="tenant-1", app_id="app-1")

    retry.assert_called_once_with(exc=broker_error, countdown=60)
    first_local_cleanup.assert_not_called()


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


def _seed_variable_file(session: Session, *, storage_key: str) -> WorkflowDraftVariableFile:
    """Persist one UploadFile + WorkflowDraftVariableFile pair for offload-cleanup tests."""
    upload_file = UploadFile(
        tenant_id="tenant-1",
        storage_type=StorageType.LOCAL,
        key=storage_key,
        name="draft-variable.json",
        size=10,
        extension="json",
        mime_type="application/json",
        used=False,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user-1",
        created_at=datetime.now(UTC),
    )
    variable_file = WorkflowDraftVariableFile(
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        upload_file_id=upload_file.id,
        size=10,
        length=10,
        value_type=SegmentType.STRING,
    )
    session.add_all([upload_file, variable_file])
    return variable_file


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

    def test_delete_draft_variable_offload_data_database_failure(self, caplog: pytest.LogCaptureFixture) -> None:
        """Test handling of database operation failures."""
        mock_session_factory = MagicMock()
        mock_session_factory.create_session.return_value.__enter__.return_value.execute.side_effect = Exception(
            "Database error"
        )

        with patch("tasks.remove_app_and_related_data_task.session_factory", mock_session_factory):
            with caplog.at_level(logging.ERROR):
                result = _delete_draft_variable_offload_data(["file-1"])

        assert result == 0
        assert "Error deleting draft variable offload data:" in caplog.text

    def test_storage_delete_runs_with_no_open_transaction(
        self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """Object storage cleanup must not run while a database transaction is open."""
        variable_files = [
            _seed_variable_file(sqlite_session, storage_key="key-1"),
            _seed_variable_file(sqlite_session, storage_key="key-2"),
        ]
        sqlite_session.commit()
        variable_file_ids = [variable_file.id for variable_file in variable_files]
        open_sessions: list[Session] = []
        open_sessions_at_storage_delete: list[int] = []

        @contextmanager
        def tracked_session() -> Generator[Session]:
            with sqlite_session_factory() as session:
                open_sessions.append(session)
                try:
                    yield session
                finally:
                    open_sessions.remove(session)

        mock_storage = MagicMock()
        mock_storage.delete.side_effect = lambda _key: open_sessions_at_storage_delete.append(len(open_sessions))

        monkeypatch.setattr(remove_app_task_module.session_factory, "create_session", tracked_session)
        monkeypatch.setattr("extensions.ext_storage.storage", mock_storage)

        result = _delete_draft_variable_offload_data(variable_file_ids)

        assert result == 2
        assert mock_storage.delete.call_count == 2
        assert open_sessions_at_storage_delete == [0, 0]
        assert not open_sessions

    def test_storage_failure_is_logged_and_not_counted(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A failing object is logged and not counted, and the DB cleanup still runs."""
        variable_files = [
            _seed_variable_file(sqlite_session, storage_key="key-1"),
            _seed_variable_file(sqlite_session, storage_key="key-2"),
        ]
        sqlite_session.commit()
        variable_file_ids = [variable_file.id for variable_file in variable_files]

        @contextmanager
        def tracked_session() -> Generator[Session]:
            with sqlite_session_factory() as session:
                yield session

        mock_storage = MagicMock()
        mock_storage.delete.side_effect = [Exception("Storage error"), None]

        monkeypatch.setattr(remove_app_task_module.session_factory, "create_session", tracked_session)
        monkeypatch.setattr("extensions.ext_storage.storage", mock_storage)

        with caplog.at_level(logging.ERROR):
            result = _delete_draft_variable_offload_data(variable_file_ids)

        assert result == 1
        # Row order is not deterministic: exactly one seeded object must have failed.
        failed_keys = [key for key in ("key-1", "key-2") if f"Failed to delete storage object {key}" in caplog.text]
        assert len(failed_keys) == 1
        with sqlite_session_factory() as verify_session:
            assert verify_session.scalars(select(UploadFile.id)).all() == []
            assert verify_session.scalars(select(WorkflowDraftVariableFile.id)).all() == []

    def test_file_ids_with_no_matching_rows_delete_nothing(
        self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """file_ids that no longer resolve to rows must not raise or touch storage."""
        _seed_variable_file(sqlite_session, storage_key="key-live")
        sqlite_session.commit()
        mock_storage = MagicMock()

        monkeypatch.setattr("extensions.ext_storage.storage", mock_storage)

        result = _delete_draft_variable_offload_data(["vf-gone"])

        assert result == 0
        mock_storage.delete.assert_not_called()
        with sqlite_session_factory() as verify_session:
            remaining = verify_session.scalars(select(WorkflowDraftVariableFile.id)).all()
        assert len(remaining) == 1


class TestDeleteDraftVariablesBatchTransactionScope:
    """The batch loop must not hold a transaction while object storage is cleaned up."""

    def test_offload_cleanup_is_called_with_no_session_open(
        self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        variable = WorkflowDraftVariable.new_node_variable(
            app_id="app-1",
            user_id="user-1",
            node_id="node-1",
            name="value",
            value=StringSegment(value="truncated"),
            node_execution_id="exec-1",
            file_id="vf-1",
        )
        other = WorkflowDraftVariable.new_node_variable(
            app_id="app-2",
            user_id="user-1",
            node_id="node-1",
            name="value",
            value=StringSegment(value="untouched"),
            node_execution_id="exec-2",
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
        assert cleaned == [["vf-1"]]
        assert not open_sessions
        sqlite_session.expire_all()
        assert sqlite_session.get(WorkflowDraftVariable, variable_id) is None
        assert sqlite_session.get(WorkflowDraftVariable, other_id) is not None

    def test_rows_without_offloaded_files_skip_cleanup(
        self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        """A batch whose rows carry no file_id must not invoke the offload cleanup."""
        variable = WorkflowDraftVariable.new_node_variable(
            app_id="app-1",
            user_id="user-1",
            node_id="node-1",
            name="value",
            value=StringSegment(value="plain"),
            node_execution_id="exec-1",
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
    @patch("tasks.remove_app_and_related_data_task._delete_records")
    @patch("tasks.remove_app_and_related_data_task.db")
    def test_delete_app_workflow_archive_logs_calls_delete_records(
        self, mock_db: MagicMock, mock_delete_records: MagicMock, sqlite_session: Session
    ) -> None:
        tenant_id = "tenant-1"
        app_id = "app-1"

        _delete_app_workflow_archive_logs(tenant_id, app_id)

        mock_delete_records.assert_called_once()
        query_sql, params, delete_func, name = mock_delete_records.call_args[0]
        assert "workflow_archive_logs" in query_sql
        assert params == {"tenant_id": tenant_id, "app_id": app_id}
        assert name == "workflow archive log"

        archive_log = WorkflowArchiveLog(
            tenant_id=str(uuid4()),
            app_id=str(uuid4()),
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
        sqlite_session.add(archive_log)
        sqlite_session.commit()

        delete_func(sqlite_session, archive_log.id)
        sqlite_session.commit()
        sqlite_session.expunge_all()

        assert sqlite_session.get(WorkflowArchiveLog, archive_log.id) is None


class TestDeleteAppStars:
    @pytest.mark.parametrize("sqlite_session", [(AppStar,)], indirect=True)
    @patch("tasks.remove_app_and_related_data_task._delete_records")
    def test_delete_app_stars_calls_delete_records(
        self, mock_delete_records: MagicMock, sqlite_session: Session
    ) -> None:
        tenant_id = "tenant-1"
        app_id = "app-1"

        _delete_app_stars(tenant_id, app_id)

        mock_delete_records.assert_called_once()
        query_sql, params, delete_func, name = mock_delete_records.call_args[0]
        assert "app_stars" in query_sql
        assert params == {"tenant_id": tenant_id, "app_id": app_id}
        assert name == "app star"

        app_star = AppStar(tenant_id=str(uuid4()), app_id=str(uuid4()), account_id=str(uuid4()))
        sqlite_session.add(app_star)
        sqlite_session.commit()

        delete_func(sqlite_session, app_star.id)
        sqlite_session.commit()
        sqlite_session.expunge_all()

        assert sqlite_session.get(AppStar, app_star.id) is None


@patch("tasks.remove_app_and_related_data_task._delete_records")
def test_personal_webapp_cleanup_keeps_other_tenants_and_apps(
    mock_delete_records: MagicMock, sqlite_session: Session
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
    _delete_account_webapps(tenant_id, app_id)
    _, params, delete_state, _ = mock_delete_records.call_args[0]
    assert params == {"tenant_id": tenant_id, "app_id": app_id}
    for state in states:
        delete_state(sqlite_session, state.id)
    sqlite_session.commit()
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

        with caplog.at_level(logging.INFO, logger="tasks.remove_app_and_related_data_task"):
            _delete_archived_workflow_run_files("tenant-1", "app-1")

        assert caplog.text.count("Archive storage not configured") == 1

    @patch("tasks.remove_app_and_related_data_task.get_archive_storage")
    def test_delete_archived_workflow_run_files_list_failure(
        self, mock_get_storage: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        storage = MagicMock()
        storage.list_objects.side_effect = Exception("list failed")
        mock_get_storage.return_value = storage

        with caplog.at_level(logging.ERROR, logger="tasks.remove_app_and_related_data_task"):
            _delete_archived_workflow_run_files("tenant-1", "app-1")

        storage.list_objects.assert_called_once_with("tenant-1/app_id=app-1/")
        storage.delete_object.assert_not_called()
        assert "Failed to list archive files for app app-1" in caplog.text

    @patch("tasks.remove_app_and_related_data_task.get_archive_storage")
    def test_delete_archived_workflow_run_files_success(
        self, mock_get_storage: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        storage = MagicMock()
        storage.list_objects.return_value = ["key-1", "key-2"]
        mock_get_storage.return_value = storage

        with caplog.at_level(logging.INFO, logger="tasks.remove_app_and_related_data_task"):
            _delete_archived_workflow_run_files("tenant-1", "app-1")

        storage.list_objects.assert_called_once_with("tenant-1/app_id=app-1/")
        storage.delete_object.assert_has_calls([call("key-1"), call("key-2")], any_order=False)
        assert "Deleted 2 archive objects for app app-1" in caplog.text
