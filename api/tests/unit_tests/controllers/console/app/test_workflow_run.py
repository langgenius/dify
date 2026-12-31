from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from inspect import unwrap
from types import SimpleNamespace
from typing import Any, Literal
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from flask import Flask, request
from flask_restx import marshal
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden

from controllers.common.errors import NotFoundError
from controllers.common.rbac import locators as rbac_locators
from controllers.console.app import workflow_run as workflow_run_module
from core.rbac import RBACPermission, RBACResourceScope
from core.tools.signature import verify_tool_file_signature
from core.workflow.file_reference import build_file_reference
from extensions.ext_application_services import ApplicationServices
from extensions.ext_database import db
from fields.workflow_run_fields import node_execution_response_source
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.file import FILE_MODEL_IDENTITY
from machinery.context import RequestContext
from models import Account, App, AppMode
from models.enums import CreatorUserRole, WorkflowRunTriggeredFrom
from models.tools import ToolFile
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from repositories.sqlalchemy_api_workflow_run_repository import DifyAPISQLAlchemyWorkflowRunRepository
from services.enterprise.rbac_service import RBACService
from services.workflow_node_execution_trace_service import WorkflowNodeExecutionTrace
from services.workflow_run_service import WorkflowRunPauseDetails, WorkflowRunPausedNode, WorkflowRunService
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_account, make_app
from tests.helpers.unit.rbac_fakes import RBACDomain

"""Controller tests for Console workflow pause details."""


def _workflow_pause_details_api_request_context(*, workspace_id: str = "tenant-1") -> RequestContext:
    return RequestContext(
        request_id="request-1",
        trace_id="trace-1",
        account_id="account-1",
        active_workspace_id=workspace_id,
    )


def _workflow_pause_details_api_mock_application_services(monkeypatch: pytest.MonkeyPatch, workflow_runs: Mock) -> None:
    monkeypatch.setattr(
        workflow_run_module,
        "application_services",
        lambda: SimpleNamespace(workflow_runs=workflow_runs),
    )


class TestWorkflowPauseDetailsApiCases:
    @staticmethod
    @pytest.mark.parametrize(
        ("form_version", "console_web_url", "expected_url"),
        [
            # Classic forms open the signed-in page on the origin that holds the Console session.
            (
                "1",
                "https://console.example.com/base/",
                "https://console.example.com/base/human-input/backstage/backstage-token",
            ),
            ("1", "", "https://web.example.com/human-input/backstage/backstage-token"),
            ("2", "https://console.example.com", "https://web.example.com/form/backstage-token"),
        ],
    )
    # spec: human-input-classic-forms/pause-details-link-to-the-backstage-page
    def test_pause_details_returns_backstage_input_url(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        form_version: Literal["1", "2"],
        console_web_url: str,
        expected_url: str,
    ) -> None:
        apply_config_overrides(monkeypatch, APP_WEB_URL="https://web.example.com/", CONSOLE_WEB_URL=console_web_url)
        workflow_runs = Mock()
        workflow_runs.get_pause_details.return_value = WorkflowRunPauseDetails(
            paused_at=datetime(2024, 1, 1, 12, 0, 0),
            paused_nodes=(
                WorkflowRunPausedNode(
                    node_id="node-1",
                    node_title="Ask Name",
                    form_id="form-1",
                    form_version=form_version,
                    form_token="backstage-token",
                ),
            ),
        )
        _workflow_pause_details_api_mock_application_services(monkeypatch, workflow_runs)
        request_context = _workflow_pause_details_api_request_context()

        api = workflow_run_module.ConsoleWorkflowPauseDetailsApi()
        handler = unwrap(api.get)
        with app.test_request_context("/console/api/workflow/run-1/pause-details", method="GET"):
            response, status = handler(api, request_context, workflow_run_id="run-1")

        assert status == 200
        assert response == {
            "paused_at": "2024-01-01T12:00:00Z",
            "paused_nodes": [
                {
                    "node_id": "node-1",
                    "node_title": "Ask Name",
                    "pause_type": {
                        "type": "human_input",
                        "form_id": "form-1",
                        "form_version": form_version,
                        "backstage_input_url": expected_url,
                    },
                }
            ],
        }
        workflow_runs.get_pause_details.assert_called_once_with(
            request_context,
            workflow_run_id="run-1",
        )

    @staticmethod
    def test_pause_details_maps_missing_or_inaccessible_run_to_not_found(
        app: Flask, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workflow_runs = Mock()
        workflow_runs.get_pause_details.return_value = None
        _workflow_pause_details_api_mock_application_services(monkeypatch, workflow_runs)
        request_context = _workflow_pause_details_api_request_context(workspace_id="other-tenant")
        api = workflow_run_module.ConsoleWorkflowPauseDetailsApi()
        handler = unwrap(api.get)

        with app.test_request_context("/console/api/workflow/run-1/pause-details", method="GET"):
            with pytest.raises(NotFoundError, match="Workflow run not found"):
                handler(api, request_context, workflow_run_id="run-1")

        workflow_runs.get_pause_details.assert_called_once_with(
            request_context,
            workflow_run_id="run-1",
        )

    @staticmethod
    def test_pause_details_returns_empty_response_for_non_paused_run(
        app: Flask, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workflow_runs = Mock()
        workflow_runs.get_pause_details.return_value = WorkflowRunPauseDetails(paused_at=None, paused_nodes=())
        _workflow_pause_details_api_mock_application_services(monkeypatch, workflow_runs)

        api = workflow_run_module.ConsoleWorkflowPauseDetailsApi()
        handler = unwrap(api.get)
        with app.test_request_context("/console/api/workflow/run-1/pause-details", method="GET"):
            response, status = handler(api, _workflow_pause_details_api_request_context(), workflow_run_id="run-1")

        assert status == 200
        assert response == {"paused_at": None, "paused_nodes": []}

    @staticmethod
    def test_pause_details_response_schema_is_registered() -> None:
        assert workflow_run_module.WorkflowPauseDetailsResponse.__name__ in workflow_run_module.console_ns.models


def _serialize_200_response(handler: Any, payload: Any) -> Any:
    response_doc = handler.__apidoc__.get("responses", {}).get("200")
    if response_doc is None:
        return payload

    response_model = response_doc[1]
    if isinstance(response_model, dict):
        return marshal(payload, response_model)
    return payload


def _account(session: Session) -> Account:
    account = make_account(name="Alice", email="alice@example.com")
    session.add(account)
    session.commit()
    return account


def _app() -> App:
    return make_app(name="Workflow run app", mode=AppMode.WORKFLOW)


def _workflow_run_api_request_context(*, workspace_id: str = "tenant-1") -> RequestContext:
    return RequestContext(
        request_id="request-1",
        trace_id="trace-1",
        account_id="account-1",
        active_workspace_id=workspace_id,
    )


def _workflow_run_api_mock_application_services(
    monkeypatch: pytest.MonkeyPatch, workflow_runs: Mock | WorkflowRunService
) -> None:
    monkeypatch.setattr(
        workflow_run_module,
        "application_services",
        lambda: SimpleNamespace(workflow_runs=workflow_runs),
    )


def _workflow_run_summary(
    session: Session, conversation_id: str | None = None, message_id: str | None = None
) -> WorkflowRun:
    created_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    workflow_run = WorkflowRun(
        id="run-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        version="v1",
        graph='{"nodes": []}',
        inputs='{"query": "hello"}',
        status=WorkflowExecutionStatus.SUCCEEDED,
        outputs='{"answer": "world"}',
        error=None,
        elapsed_time=1.5,
        total_tokens=10,
        total_steps=2,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        finished_at=created_at,
        exceptions_count=0,
    )
    workflow_run.created_at = created_at
    if conversation_id is not None:
        workflow_run.conversation_id = conversation_id  # pyrefly: ignore[missing-attribute]
    if message_id is not None:
        workflow_run.message_id = message_id  # pyrefly: ignore[missing-attribute]
    workflow_run.retry_index = 0  # pyrefly: ignore[missing-attribute]
    session.add(workflow_run)
    session.commit()
    return workflow_run


def _workflow_run_node_execution(session: Session) -> WorkflowNodeExecutionModel:
    created_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    execution = WorkflowNodeExecutionModel(
        id="node-exec-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        workflow_run_id="run-1",
        index=1,
        predecessor_node_id=None,
        node_execution_id="node-execution-1",
        node_id="node-1",
        node_type="start",
        title="Start",
        agent_workspace_binding_id=None,
        inputs=json.dumps({"query": "hello"}),
        process_data=json.dumps({"step": "prepared"}),
        outputs=json.dumps({"answer": "world"}),
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        error=None,
        elapsed_time=1.0,
        execution_metadata=json.dumps({"total_tokens": 3}),
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        finished_at=created_at,
    )
    execution.created_at = created_at
    execution.offload_data = []
    session.add(execution)
    session.commit()
    return execution


class TestWorkflowRunApiCases:
    @staticmethod
    def test_workflow_run_list_returns_frontend_history_contract(
        app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        _account(sqlite_session)
        workflow_run = _workflow_run_summary(sqlite_session)
        workflow_runs = Mock()
        workflow_runs.get_paginate_workflow_runs.return_value = SimpleNamespace(
            limit=10,
            has_more=False,
            data=[workflow_run],
        )
        _workflow_run_api_mock_application_services(monkeypatch, workflow_runs)
        request_context = _workflow_run_api_request_context()

        api = workflow_run_module.WorkflowRunListApi()
        handler = unwrap(api.get)

        with app.test_request_context("/apps/app-1/workflow-runs?limit=10", method="GET"):
            payload = handler(
                api,
                sqlite_session,
                workflow_run_module.WorkflowRunListQuery(limit=10),
                request_context,
                app_model=_app(),
            )

        response = _serialize_200_response(api.get, payload)

        assert response["limit"] == 10
        assert response["has_more"] is False
        assert response["data"][0] == {
            "id": "run-1",
            "version": "v1",
            "status": "succeeded",
            "elapsed_time": 1.5,
            "total_tokens": 10,
            "total_steps": 2,
            "created_by_account": {"id": "account-1", "name": "Alice", "email": "alice@example.com"},
            "created_at": 1767323045,
            "finished_at": 1767323045,
            "exceptions_count": 0,
            "retry_index": 0,
        }
        workflow_runs.get_paginate_workflow_runs.assert_called_once_with(
            request_context,
            app_id="app-1",
            args={"limit": 10},
            triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        )

    @staticmethod
    def test_advanced_chat_workflow_run_list_keeps_message_fields(
        app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        _account(sqlite_session)
        workflow_run = _workflow_run_summary(
            sqlite_session,
            conversation_id="conversation-1",
            message_id="message-1",
        )
        workflow_runs = Mock()
        workflow_runs.get_paginate_advanced_chat_workflow_runs.return_value = SimpleNamespace(
            limit=1,
            has_more=True,
            data=[workflow_run],
        )
        _workflow_run_api_mock_application_services(monkeypatch, workflow_runs)
        request_context = _workflow_run_api_request_context()

        api = workflow_run_module.AdvancedChatAppWorkflowRunListApi()
        handler = unwrap(api.get)

        with app.test_request_context("/apps/app-1/advanced-chat/workflow-runs?limit=1", method="GET"):
            payload = handler(
                api,
                sqlite_session,
                workflow_run_module.WorkflowRunListQuery(limit=1),
                request_context,
                app_model=_app(),
            )

        response = _serialize_200_response(api.get, payload)

        assert response["data"][0]["conversation_id"] == "conversation-1"
        assert response["data"][0]["message_id"] == "message-1"
        workflow_runs.get_paginate_advanced_chat_workflow_runs.assert_called_once_with(
            request_context,
            app_id="app-1",
            args={"limit": 1},
            triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
        )

    @staticmethod
    def test_workflow_run_count_passes_filters_to_application_service(
        app: Flask, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        workflow_runs = Mock()
        workflow_runs.get_workflow_runs_count.return_value = {
            "total": 2,
            "running": 0,
            "succeeded": 2,
            "failed": 0,
            "stopped": 0,
            "partial-succeeded": 0,
        }
        _workflow_run_api_mock_application_services(monkeypatch, workflow_runs)
        request_context = _workflow_run_api_request_context()
        query = workflow_run_module.WorkflowRunCountQuery(
            status="succeeded",
            time_range="7d",
            triggered_from="app-run",
        )

        api = workflow_run_module.WorkflowRunCountApi()
        handler = unwrap(api.get)
        with app.test_request_context("/apps/app-1/workflow-runs/count", method="GET"):
            payload = handler(api, query, request_context, app_model=_app())

        assert payload == {
            "total": 2,
            "running": 0,
            "succeeded": 2,
            "failed": 0,
            "stopped": 0,
            "partial_succeeded": 0,
        }
        workflow_runs.get_workflow_runs_count.assert_called_once_with(
            request_context,
            app_id="app-1",
            status="succeeded",
            time_range="7d",
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        )

    @staticmethod
    def test_workflow_run_detail_returns_frontend_detail_contract(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        application_service_graph: ApplicationServices,
    ) -> None:
        _account(sqlite_session)
        _workflow_run_summary(sqlite_session)
        monkeypatch.setitem(app.extensions, "application_services", application_service_graph)
        request_context = _workflow_run_api_request_context()

        api = workflow_run_module.WorkflowRunDetailApi()
        handler = unwrap(api.get)

        with app.test_request_context("/apps/app-1/workflow-runs/run-1", method="GET"):
            payload = handler(api, sqlite_session, request_context, app_model=_app(), run_id="run-1")

        response = _serialize_200_response(api.get, payload)

        assert response == {
            "id": "run-1",
            "version": "v1",
            "graph": {"nodes": []},
            "inputs": {"query": "hello"},
            "status": "succeeded",
            "outputs": {"answer": "world"},
            "error": None,
            "elapsed_time": 1.5,
            "total_tokens": 10,
            "total_steps": 2,
            "created_by_role": "account",
            "created_by_account": {"id": "account-1", "name": "Alice", "email": "alice@example.com"},
            "created_by_end_user": None,
            "created_at": 1767323045,
            "finished_at": 1767323045,
            "exceptions_count": 0,
        }

    @staticmethod
    @pytest.mark.parametrize(
        ("creator_role", "creator_id", "should_refresh"),
        [
            (CreatorUserRole.ACCOUNT, "account-1", True),
            (CreatorUserRole.ACCOUNT, "account-2", False),
            (CreatorUserRole.END_USER, "account-1", False),
        ],
    )
    def test_run_detail_refreshes_only_the_runners_own_tool_videos(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        application_service_graph: ApplicationServices,
        creator_role: CreatorUserRole,
        creator_id: str,
        should_refresh: bool,
    ) -> None:
        monkeypatch.setitem(app.extensions, "application_services", application_service_graph)
        _account(sqlite_session)
        run = _workflow_run_summary(sqlite_session)
        caller = _workflow_run_api_request_context()

        def store(tenant: str, owner: str, mime: str) -> str:
            """Persist an independent file row and return its generated ID."""
            row = ToolFile(tenant_id=tenant, user_id=owner, mimetype=mime, conversation_id=None, file_key=str(uuid4()))
            sqlite_session.add(row)
            sqlite_session.flush()
            return row.id

        owned = store("tenant-1", "account-1", "video/mp4")
        video = {
            "dify_model_identity": FILE_MODEL_IDENTITY,
            "type": "video",
            "transfer_method": "tool_file",
            "mime_type": "video/mp4",
            "related_id": owned,
            "url": "/files/tools/expired.mp4",
        }
        excluded = [
            {**video, "related_id": store("tenant-2", "account-1", "video/mp4")},
            {**video, "related_id": store("tenant-1", "account-2", "video/mp4")},
            {**video, "related_id": store("tenant-1", "account-1", "text/plain")},
            {**video, "related_id": str(uuid4())},
            {**video, "related_id": "invalid"},
            {**video, "url": None},
            {**video, "transfer_method": "remote_url"},
            {**video, "dify_model_identity": "custom"},
        ]
        canonical = {**video, "related_id": None, "reference": build_file_reference(record_id=owned)}
        outputs = {"single": video, "clips": [canonical, *excluded]}
        run.created_by_role = creator_role
        run.created_by = creator_id
        run.outputs = json.dumps(outputs)
        sqlite_session.commit()
        api = workflow_run_module.WorkflowRunDetailApi()
        with app.test_request_context("/apps/app-1/workflow-runs/run-1"):
            response = unwrap(api.get)(api, sqlite_session, caller, app_model=_app(), run_id=run.id)
        result = response["outputs"]
        sqlite_session.refresh(run)
        assert run.outputs_dict == outputs
        if not should_refresh:
            assert result == outputs
            return
        for item in (result["single"], result["clips"][0]):
            url = urlsplit(item["url"])
            assert url.path == f"/files/tools/{owned}.mp4"
            query = parse_qs(url.query)
            assert verify_tool_file_signature(
                file_id=owned, timestamp=query["timestamp"][0], nonce=query["nonce"][0], sign=query["sign"][0]
            )
        assert result["clips"][1:] == excluded

    @staticmethod
    def test_workflow_run_detail_maps_missing_run_to_not_found(
        app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        workflow_runs = Mock()
        workflow_runs.get_workflow_run.return_value = None
        _workflow_run_api_mock_application_services(monkeypatch, workflow_runs)
        request_context = _workflow_run_api_request_context(workspace_id="tenant-2")
        api = workflow_run_module.WorkflowRunDetailApi()
        handler = unwrap(api.get)

        with app.test_request_context("/apps/app-1/workflow-runs/run-1", method="GET"):
            with pytest.raises(NotFoundError, match="Workflow run not found"):
                handler(api, sqlite_session, request_context, app_model=_app(), run_id="run-1")

        workflow_runs.get_workflow_run.assert_called_once_with(
            request_context,
            app_id="app-1",
            run_id="run-1",
        )

    @staticmethod
    def test_workflow_run_node_executions_return_frontend_trace_contract(
        app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        _account(sqlite_session)
        execution = _workflow_run_node_execution(sqlite_session)
        workflow_runs = Mock()
        workflow_runs.get_workflow_run_node_executions.return_value = [
            node_execution_response_source(execution, session=sqlite_session)
        ]
        _workflow_run_api_mock_application_services(monkeypatch, workflow_runs)
        monkeypatch.setattr(db, "session", lambda: sqlite_session)
        request_context = _workflow_run_api_request_context()

        api = workflow_run_module.WorkflowRunNodeExecutionListApi()
        handler = unwrap(api.get)

        with app.test_request_context("/apps/app-1/workflow-runs/run-1/node-executions", method="GET"):
            payload = handler(api, request_context, app_model=_app(), run_id="run-1")

        response = _serialize_200_response(api.get, payload)

        assert response == {
            "data": [
                {
                    "id": "node-exec-1",
                    "index": 1,
                    "predecessor_node_id": None,
                    "node_id": "node-1",
                    "node_type": "start",
                    "title": "Start",
                    "inputs": {"query": "hello"},
                    "process_data": {"step": "prepared"},
                    "outputs": {"answer": "world"},
                    "status": "succeeded",
                    "error": None,
                    "elapsed_time": 1.0,
                    "execution_metadata": {"total_tokens": 3},
                    "extras": {},
                    "created_at": 1767323045,
                    "created_by_role": "account",
                    "created_by_account": {"id": "account-1", "name": "Alice", "email": "alice@example.com"},
                    "created_by_end_user": None,
                    "finished_at": 1767323045,
                    "inputs_truncated": False,
                    "outputs_truncated": False,
                    "process_data_truncated": False,
                }
            ]
        }
        workflow_runs.get_workflow_run_node_executions.assert_called_once_with(
            request_context,
            app_id="app-1",
            run_id="run-1",
        )

    @staticmethod
    @pytest.fixture
    def workflow_run_service(sqlite_session_factory: sessionmaker[Session]) -> WorkflowRunService:
        return WorkflowRunService(
            session_factory=sqlite_session_factory,
            workflow_runs=DifyAPISQLAlchemyWorkflowRunRepository(sqlite_session_factory),
            node_executions=DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory),
        )

    @staticmethod
    @pytest.mark.parametrize("source_access", ["granted", "maintainer", "rbac-disabled"])
    def test_workflow_tool_children_preserve_source_identity(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        rbac_domain: RBACDomain,
        config_overrides: Callable[..., None],
        source_access: str,
        workflow_run_service: WorkflowRunService,
        mocker: MockerFixture,
    ) -> None:
        config_overrides(RBAC_ENABLED=source_access != "rbac-disabled")
        monkeypatch.setattr(rbac_locators, "application_services", lambda: rbac_domain)
        sqlite_session.add(
            make_app(app_id="source-app", maintainer="account-1" if source_access == "maintainer" else None)
        )
        sqlite_session.commit()
        monkeypatch.setattr(db, "session", sqlite_session)
        check_access = mocker.patch.object(RBACService.CheckAccess, "check", return_value=source_access == "granted")
        workflow_runs = workflow_run_service
        child_traces = [
            WorkflowNodeExecutionTrace(
                id="child-row",
                tenant_id="tenant-1",
                app_id="source-app",
                workflow_id="source-workflow",
                triggered_from="workflow-tool",
                node_execution_id="source-execution",
                created_by="account-1",
                outputs={"answer": "world"},
            )
        ]
        get_children = mocker.patch.object(
            workflow_runs, "get_workflow_tool_node_executions", return_value=child_traces
        )
        _workflow_run_api_mock_application_services(monkeypatch, workflow_runs)
        context = _workflow_run_api_request_context()
        api = workflow_run_module.WorkflowToolNodeExecutionListApi()
        handler = unwrap(api.get)
        with app.test_request_context("/apps/app-1/workflow-runs/run-1/node-executions/parent/children"):
            response = handler(api, context, app_model=_app(), run_id="run-1", node_execution_id="parent")
            get_children.return_value = None
            with pytest.raises(NotFoundError, match="Workflow run not found"):
                handler(api, context, app_model=_app(), run_id="run-1", node_execution_id="parent")
        assert response["data"][0]["node_execution_id"] == "source-execution"
        assert response["data"][0]["outputs"] == {"answer": "world"}
        if source_access == "granted":
            check_access.assert_called_once_with(
                "tenant-1",
                "account-1",
                scene=RBACPermission.APP_CREATE_AND_MANAGEMENT,
                resource_type=RBACResourceScope.APP,
                resource_id="source-app",
            )
        else:
            check_access.assert_not_called()
        get_children.assert_called_with(context, app_id="app-1", run_id="run-1", node_execution_id="parent")

    @staticmethod
    @pytest.mark.parametrize("source_app_ids", [("source-app",), ("allowed-source", "source-app")])
    def test_workflow_tool_children_deny_any_unauthorized_source(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        rbac_domain: RBACDomain,
        config_overrides: Callable[..., None],
        source_app_ids: tuple[str, ...],
        workflow_run_service: WorkflowRunService,
        mocker: MockerFixture,
    ) -> None:
        config_overrides(RBAC_ENABLED=True)
        monkeypatch.setattr(rbac_locators, "application_services", lambda: rbac_domain)
        sqlite_session.add_all(make_app(app_id=app_id) for app_id in ("app-1", "allowed-source", "source-app"))
        sqlite_session.commit()
        monkeypatch.setattr(db, "session", sqlite_session)
        check_access = mocker.patch.object(
            RBACService.CheckAccess,
            "check",
            side_effect=lambda *_args, resource_id, **_kwargs: resource_id != "source-app",
        )
        workflow_runs = workflow_run_service
        child_traces = [
            WorkflowNodeExecutionTrace(
                id=f"{app_id}-row",
                tenant_id="tenant-1",
                app_id=app_id,
                workflow_id=f"{app_id}-workflow",
                triggered_from="workflow-tool",
                created_by="account-1",
                inputs={"secret": "source input"},
                process_data={"secret": "source internals"},
                outputs={"secret": "source output"},
            )
            for app_id in source_app_ids
        ]
        get_children = mocker.patch.object(
            workflow_runs, "get_workflow_tool_node_executions", return_value=child_traces
        )
        _workflow_run_api_mock_application_services(monkeypatch, workflow_runs)
        context = _workflow_run_api_request_context()
        api = workflow_run_module.WorkflowToolNodeExecutionListApi()
        handler = unwrap(api.get)

        with app.test_request_context("/apps/app-1/workflow-runs/run-1/node-executions/parent/children"):
            request.view_args = {"app_id": "app-1"}
            with pytest.raises(Forbidden, match="permission to view this tool's internal execution details") as error:
                handler(api, context, app_model=_app(), run_id="run-1", node_execution_id="parent")

        assert error.value.code == 403
        assert check_access.call_args.kwargs["resource_id"] == "source-app"
        get_children.assert_called_once_with(context, app_id="app-1", run_id="run-1", node_execution_id="parent")
