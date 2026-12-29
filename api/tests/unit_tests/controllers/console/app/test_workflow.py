from __future__ import annotations

import inspect
import json
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime
from inspect import unwrap
from types import SimpleNamespace
from typing import Final, NoReturn, Protocol, override
from unittest.mock import Mock

import pytest
from flask import Flask
from pydantic import ValidationError
from pytest_mock import MockerFixture
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import BadRequest, HTTPException, NotFound, ServiceUnavailable, UnprocessableEntity

from controllers.common.errors import InvalidArgumentError
from controllers.common.rbac import RBAC_CHECKS_ATTR
from controllers.console.app import workflow as workflow_module
from controllers.console.app.error import DraftWorkflowNotExist, DraftWorkflowNotSync, TriggerNodeLimitExceededError
from controllers.console.app.workflow import (
    ConvertToWorkflowApi,
    EvaluationPublishedWorkflowApi,
    HumanInputDeliveryTestPayload,
    HumanInputFormPreviewPayload,
    HumanInputFormPreviewSubmitPayload,
    WorkflowKindConvertApi,
)
from controllers.console.wraps import validate_request
from core.helper import encrypter
from core.workflow.human_input_adapter import EmailDeliveryConfig, EmailDeliveryMethod, EmailRecipients
from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from extensions.ext_application_services import ApplicationServices
from graphon.file import File, FileTransferMethod, FileType
from graphon.variables import SecretVariable, StringVariable, VariableBase
from graphon.variables.variables import RAGPipelineVariable
from models import Account as _workflow_convert_api_Account
from models import App as _workflow_convert_api_App
from models import App as _workflow_human_input_debug_api_App
from models.account import Account as _workflow_Account
from models.account import Account as _workflow_human_input_debug_api_Account
from models.account import TenantAccountRole
from models.agent import WorkflowAgentBindingType, WorkflowAgentNodeBinding
from models.agent_config_entities import DeclaredOutputConfig, DeclaredOutputType, WorkflowNodeJobConfig
from models.model import App as _workflow_App
from models.model import AppMode, IconType
from models.workflow import EnvironmentVariableMappingDict, Workflow, WorkflowType
from repositories.workflow_collaboration_repository import WorkflowOnlineUsersHash
from services import workflow_variable_reference_validator as variable_reference_validator
from services.app.access import AppAccessFilter
from services.errors.app import TriggerNodeLimitExceededError as TriggerNodeLimitExceededServiceError
from services.human_input_delivery_test_service import DeliveryTestContext
from services.workflow_service import PreparedHumanInputDeliveryTest, WorkflowService
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.controllers.error_body import raised_error
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant


def _account(*, account_id: str = "user-1") -> _workflow_Account:
    """Build a real account; account_id pins the acting identity a test asserts on."""
    account = _workflow_Account(name="Alice", email="alice@example.com")
    account.id = account_id
    return account


def _workflow_app(*, app_id: str = "app", tenant_id: str = "t1") -> _workflow_App:
    return _workflow_App(
        id=app_id,
        tenant_id=tenant_id,
        name="Workflow App",
        description="",
        mode=AppMode.WORKFLOW,
        enable_site=True,
        enable_api=True,
        max_active_requests=0,
    )


_DEFAULT_CREATED_AT: Final = datetime(2024, 1, 1, 12, 0, 0)
_DEFAULT_UPDATED_AT: Final = datetime(2024, 1, 1, 12, 1, 0)


def _make_workflow(
    *,
    graph_dict: dict[str, object] | None = None,
    features_dict: dict[str, object] | None = None,
    environment_variables: Sequence[VariableBase] | None = None,
    conversation_variables: Sequence[VariableBase] | None = None,
    rag_pipeline_variables: Sequence[Mapping[str, object] | RAGPipelineVariable] | None = None,
    created_at: datetime = _DEFAULT_CREATED_AT,
    updated_at: datetime | None = _DEFAULT_UPDATED_AT,
) -> Workflow:
    """Build a persisted-looking workflow with the values the console controller tests expect.

    Every keyword is optional; omitting one keeps the historical default.
    """
    graph: dict[str, object] = {"nodes": [], "edges": []} if graph_dict is None else graph_dict
    features: dict[str, object] = {"file_upload": {"enabled": False}} if features_dict is None else features_dict
    if environment_variables is None:
        environment_variables = [
            SecretVariable(
                id="env-1",
                name="API_KEY",
                value="plain-token",
                selector=["env", "API_KEY"],
                description="API key",
            )
        ]
    if conversation_variables is None:
        conversation_variables = [
            StringVariable(
                id="conv-1",
                name="topic",
                value="hello",
                selector=["conversation", "topic"],
                description="Topic",
            )
        ]
    if rag_pipeline_variables is None:
        rag_pipeline_variables = [
            RAGPipelineVariable.model_validate(
                {
                    "variable": "query",
                    "type": "text-input",
                    "label": "Query",
                    "belong_to_node_id": "shared",
                    "max_length": 0,
                    "required": False,
                    "unit": "",
                    "default_value": "",
                    "options": [],
                    "placeholder": "",
                    "tooltips": "",
                    "allowed_file_types": ["custom"],
                    "allowed_file_extensions": [".pdf"],
                    "allowed_file_upload_methods": ["local_file"],
                }
            )
        ]
    workflow = Workflow(
        id="workflow-1",
        tenant_id="t1",
        app_id="app",
        type=WorkflowType.WORKFLOW,
        version="1",
        graph=json.dumps(graph),
        _features=json.dumps(features),
        marked_name="Release 1",
        marked_comment="Initial release",
        created_by="user-1",
        updated_by=None,
    )
    workflow.created_at = created_at
    if updated_at is None:
        # The controllers serialise `workflow.updated_at or workflow.created_at`, because a draft that
        # was never persisted has no `updated_at` yet. Dropping the attribute leaves the mapped column
        # unset, which reads back as `None` without inventing a value for a non-nullable column.
        del workflow.updated_at
    else:
        workflow.updated_at = updated_at
    workflow.environment_variables = environment_variables
    workflow.conversation_variables = conversation_variables
    workflow.rag_pipeline_variables = rag_pipeline_variables
    return workflow


class TestWorkflowCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def _identity_workflow_encryption(monkeypatch: pytest.MonkeyPatch) -> None:
        """Keep variable serialization focused on ORM behavior, not the external key provider."""

        monkeypatch.setattr(encrypter, "encrypt_token", lambda *, tenant_id, token: token)
        monkeypatch.setattr(encrypter, "decrypt_token", lambda *, tenant_id, token: token)

    @staticmethod
    @pytest.mark.parametrize(
        "advisory", ["clean", "warning", "checker-error", "formatter-error", "empty", "non-object", "invalid-json"]
    )
    def test_publish_workflow_returns_success(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        advisory: str,
    ) -> None:
        current_user = _account(account_id="account-1")
        app_model = _workflow_app(app_id="app-1", tenant_id="tenant-1")
        sqlite_session.add(app_model)
        sqlite_session.commit()
        graph = {
            "nodes": [
                {"id": "start", "data": {"type": "start"}},
                {"id": "branch", "data": {"type": "if-else"}},
                {"id": "producer", "data": {"type": "code", "title": "Producer"}},
                {
                    "id": "consumer",
                    "data": {"type": "answer", "title": "Consumer", "answer": "{{#producer.text#}}"},
                },
            ],
            "edges": [
                {"source": "start", "target": "branch"},
                {"source": "branch", "target": "producer", "sourceHandle": "true"},
                {"source": "branch", "target": "consumer", "sourceHandle": "false"},
            ],
        }
        # The published workflow is a real row-free model so the controller reads
        # the same columns it reads in production; created_at stays the fixed value
        # the test asserts on rather than the column default.
        workflow = Workflow(
            id="published-workflow",
            tenant_id="tenant-1",
            app_id="app-1",
            type=WorkflowType.WORKFLOW,
            version="1",
            created_by="account-1",
        )
        # The "empty" case publishes a workflow whose stored graph is absent, which the
        # advisory checker treats the same as an empty string.
        graphs_by_advisory = {"clean": "{}", "empty": None, "non-object": "[]", "invalid-json": "{"}
        workflow.graph = graphs_by_advisory.get(advisory, json.dumps(graph)) or ""
        workflow.created_at = datetime(2026, 8, 17, 12, 0, 0)

        published: list[tuple[_workflow_App, _workflow_Account]] = []

        def publish_workflow(*, app_model: _workflow_App, account: _workflow_Account, **_kwargs: object) -> Workflow:
            published.append((app_model, account))
            return workflow

        def raise_checker(*_args: object, **_kwargs: object) -> NoReturn:
            raise RuntimeError("checker")

        def raise_formatter(*_args: object, **_kwargs: object) -> NoReturn:
            raise RuntimeError("format")

        if advisory == "checker-error":
            monkeypatch.setattr(variable_reference_validator, "validate_variable_references", raise_checker)
        elif advisory == "formatter-error":
            monkeypatch.setattr(variable_reference_validator, "format_variable_reference_errors", raise_formatter)

        service = WorkflowService(session_maker=sessionmaker(bind=sqlite_session.get_bind()))
        monkeypatch.setattr(service, "publish_workflow", publish_workflow)
        monkeypatch.setattr(workflow_module, "WorkflowService", lambda: service)
        with app.test_request_context("/apps/app-1/workflows/publish", method="POST", json={}):
            response = inspect.unwrap(workflow_module.PublishedWorkflowApi.post)(
                workflow_module.PublishedWorkflowApi(),
                workflow_module.PublishWorkflowPayload.model_validate({}),
                current_user,
                app_model,
            )

        assert response["result"] == "success"
        sqlite_session.expire_all()
        persisted_app = sqlite_session.get(_workflow_App, app_model.id)
        assert persisted_app is not None
        assert persisted_app.workflow_id == workflow.id
        assert persisted_app.updated_by == current_user.id
        assert published == [(app_model, current_user)]
        assert isinstance(response["created_at"], int)
        if advisory == "warning":
            assert "Consumer" in response["warning"]
            assert "Producer" in response["warning"]
            assert "skipped branch" in response["warning"]
        else:
            assert "warning" not in response

    @staticmethod
    @pytest.mark.parametrize("error_type", [RuntimeError, workflow_module.WorkflowToolEndUserAuthError])
    def test_publish_workflow_rolls_back_on_service_failure(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_engine: Engine,
        error_type: type[Exception],
    ) -> None:
        app_model = _workflow_app(app_id="app-1", tenant_id="tenant-1")
        sqlite_session.add(app_model)
        sqlite_session.commit()

        def fail_after_update(*, session: Session, **_kwargs: object) -> None:
            persisted_app = session.get(_workflow_App, app_model.id)
            assert persisted_app is not None
            persisted_app.name = "changed"
            session.flush()
            raise error_type("publish failed")

        service = workflow_module.WorkflowService(session_maker=sessionmaker(bind=sqlite_engine))
        monkeypatch.setattr(service, "publish_workflow", fail_after_update)
        monkeypatch.setattr(workflow_module, "WorkflowService", lambda: service)
        current_user = _workflow_Account(name="Test", email="test@example.com")
        current_user.id = "account-1"
        with app.test_request_context("/apps/app-1/workflows/publish", method="POST", json={}):
            expected_error = BadRequest if error_type is workflow_module.WorkflowToolEndUserAuthError else RuntimeError
            with pytest.raises(expected_error, match="publish failed"):
                inspect.unwrap(workflow_module.PublishedWorkflowApi.post)(
                    workflow_module.PublishedWorkflowApi(),
                    workflow_module.PublishWorkflowPayload.model_validate({}),
                    current_user,
                    app_model,
                )

        sqlite_session.expire_all()
        persisted_app = sqlite_session.get(_workflow_App, app_model.id)
        assert persisted_app is not None
        assert persisted_app.name == "Workflow App"
        assert persisted_app.workflow_id is None

    @staticmethod
    def test_publish_workflow_reports_the_trigger_node_limit(
        app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        app_model = _workflow_app(app_id="app-1", tenant_id="tenant-1")
        sqlite_session.add(app_model)
        sqlite_session.commit()

        class OverLimitWorkflowService:
            def publish_workflow(self, **_kwargs: object) -> NoReturn:
                raise TriggerNodeLimitExceededServiceError(count=3, limit=2)

        monkeypatch.setattr(workflow_module, "WorkflowService", OverLimitWorkflowService)
        current_user = _workflow_Account(name="Test", email="test@example.com")
        current_user.id = "account-1"
        with app.test_request_context("/apps/app-1/workflows/publish", method="POST", json={}):
            with pytest.raises(TriggerNodeLimitExceededError) as exc_info:
                inspect.unwrap(workflow_module.PublishedWorkflowApi.post)(
                    workflow_module.PublishedWorkflowApi(),
                    workflow_module.PublishWorkflowPayload.model_validate({}),
                    current_user,
                    app_model,
                )

        assert exc_info.value.code == 403
        assert exc_info.value.data == {
            "code": "trigger_node_limit_exceeded",
            "message": TriggerNodeLimitExceededError.description,
            "status": 403,
            "details": {"count": 3, "limit": 2},
        }

    @staticmethod
    @pytest.mark.parametrize("transaction_fails", [False, True], ids=["commit-succeeds", "commit-fails"])
    def test_delete_workflow_retires_candidates_only_after_transaction_exit(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        transaction_fails: bool,
        application_service_graph: ApplicationServices,
    ) -> None:
        current_user = SimpleNamespace(id="account-1")
        app_model = SimpleNamespace(id="app-1", tenant_id="tenant-1")
        session = Mock()
        events: list[str] = []
        error = RuntimeError("commit failed")
        workflow_service = SimpleNamespace(
            delete_workflow=Mock(side_effect=lambda **_kwargs: events.append("delete") or ["inline-agent"])
        )

        @contextmanager
        def transaction() -> Generator[Session]:
            events.append("transaction-enter")
            yield session
            events.append("transaction-exit")
            if transaction_fails:
                raise error

        monkeypatch.setattr(workflow_module, "WorkflowService", Mock(return_value=workflow_service))
        monkeypatch.setattr(
            workflow_module,
            "sessionmaker",
            lambda _engine: SimpleNamespace(begin=transaction),
        )
        monkeypatch.setattr(workflow_module, "db", SimpleNamespace(engine=object()))
        retire_unowned = Mock(side_effect=lambda **_kwargs: events.append("retire"))
        monkeypatch.setitem(app.extensions, "application_services", application_service_graph)
        monkeypatch.setattr(application_service_graph.workflow_agent_retirement, "retire_unowned", retire_unowned)

        with app.test_request_context("/apps/app-1/workflows/workflow-1", method="DELETE"):
            if transaction_fails:
                with pytest.raises(RuntimeError) as exc_info:
                    inspect.unwrap(workflow_module.WorkflowByIdApi.delete)(
                        workflow_module.WorkflowByIdApi(),
                        current_user,
                        app_model,
                        "workflow-1",
                    )
                assert exc_info.value is error
            else:
                response = inspect.unwrap(workflow_module.WorkflowByIdApi.delete)(
                    workflow_module.WorkflowByIdApi(),
                    current_user,
                    app_model,
                    "workflow-1",
                )
                assert response == (None, 204)

        assert events == ["transaction-enter", "delete", "transaction-exit"] + ([] if transaction_fails else ["retire"])
        if transaction_fails:
            retire_unowned.assert_not_called()
        else:
            retire_unowned.assert_called_once_with(
                tenant_id=app_model.tenant_id,
                agent_ids=["inline-agent"],
                account_id=current_user.id,
            )

    @staticmethod
    def test_parse_file_no_config(monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(workflow_module.FileUploadConfigManager, "convert", lambda *_args, **_kwargs: None)
        workflow = _make_workflow(features_dict={})

        assert workflow_module._parse_file(workflow, files=[{"id": "f"}]) == []

    @staticmethod
    def test_parse_file_with_config(monkeypatch: pytest.MonkeyPatch) -> None:
        config = object()
        file_list = [
            File(
                tenant_id="t1",
                file_type=FileType.IMAGE,
                transfer_method=FileTransferMethod.REMOTE_URL,
                remote_url="http://u",
            )
        ]
        built: list[dict[str, object]] = []

        def build_from_mappings(**kwargs: object) -> Sequence[File]:
            built.append(kwargs)
            return file_list

        monkeypatch.setattr(workflow_module.FileUploadConfigManager, "convert", lambda *_args, **_kwargs: config)
        monkeypatch.setattr(workflow_module.file_factory, "build_from_mappings", build_from_mappings)

        workflow = _make_workflow(features_dict={})
        result = workflow_module._parse_file(workflow, files=[{"id": "f"}])

        assert result == file_list
        assert len(built) == 1

    @staticmethod
    def test_sync_draft_workflow_invalid_content_type(app: Flask, sqlite_session: Session) -> None:
        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context("/apps/app/workflows/draft", method="POST", data="x", content_type="text/html"):
            with pytest.raises(HTTPException) as exc:
                handler(api, _account(), sqlite_session, app_model=_workflow_app())

        assert exc.value.code == 415

    @staticmethod
    def test_sync_draft_workflow_invalid_json(app: Flask, sqlite_session: Session) -> None:
        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            data="[]",
            content_type="application/json",
        ):
            response, status = raised_error(lambda: handler(api, _account(), sqlite_session, app_model=_workflow_app()))

        assert status == 400
        assert response["message"] == "Invalid JSON data"

    @staticmethod
    def test_sync_draft_workflow_success(app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
        workflow = _make_workflow(updated_at=None, created_at=datetime(2024, 1, 1))

        monkeypatch.setattr(
            workflow_module.variable_factory, "build_environment_variable_from_mapping", lambda *_args: "env"
        )
        monkeypatch.setattr(
            workflow_module.variable_factory, "build_conversation_variable_from_mapping", lambda *_args: "conv"
        )

        sync_draft_workflow = Mock(return_value=workflow)
        service = SimpleNamespace(sync_draft_workflow=sync_draft_workflow)
        captured_session_makers: list[sessionmaker[Session]] = []

        def build_service(*, session_maker: sessionmaker[Session]) -> SimpleNamespace:
            captured_session_makers.append(session_maker)
            return service

        monkeypatch.setattr(workflow_module, "WorkflowService", build_service)

        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            json={"graph": {}, "features": {}, "hash": "h"},
        ):
            response = handler(api, _account(), sqlite_session, app_model=_workflow_app())

        assert response["result"] == "success"
        assert len(captured_session_makers) == 1
        assert captured_session_makers[0].kw["bind"] is sqlite_session.get_bind()
        assert sync_draft_workflow.call_args.kwargs["environment_variables"] == []
        assert sync_draft_workflow.call_args.kwargs["preserve_environment_variables"] is True
        assert sync_draft_workflow.call_args.kwargs["serialize_creation"] is True

    @staticmethod
    @pytest.mark.parametrize("content_type", ["application/json", "text/plain"])
    @pytest.mark.parametrize("confirmation", [{}, {"force": False}], ids=["missing-force", "force-false"])
    def test_sync_draft_workflow_rejects_empty_graph_without_confirmation(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        content_type: str,
        confirmation: dict[str, bool],
    ) -> None:
        workflow_service = Mock()
        monkeypatch.setattr(workflow_module, "WorkflowService", workflow_service)
        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            data=json.dumps({"graph": {"nodes": [], "edges": []}, "features": {}, "hash": "h", **confirmation}),
            content_type=content_type,
        ):
            with pytest.raises(InvalidArgumentError) as exc:
                handler(api, _account(), sqlite_session, app_model=_workflow_app())

        assert exc.value.code == 400
        assert exc.value.description == "Saving an empty workflow requires force=true."
        workflow_service.assert_not_called()

    @staticmethod
    @pytest.mark.parametrize("content_type", ["application/json", "text/plain"])
    @pytest.mark.parametrize(
        ("graph", "confirmation"),
        [
            ({"nodes": [], "edges": []}, {"force": True}),
            ({"nodes": [{"id": "start"}], "edges": []}, {}),
            ({"nodes": [], "edges": [{"id": "edge-1", "source": "start", "target": "end"}]}, {}),
        ],
        ids=["confirmed-empty-graph", "nodes-without-edges", "edges-without-nodes"],
    )
    def test_sync_draft_workflow_saves_confirmed_empty_or_nonempty_graph(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        content_type: str,
        graph: dict[str, list[dict[str, str]]],
        confirmation: dict[str, bool],
    ) -> None:
        workflow = SimpleNamespace(unique_hash="next-hash", updated_at=None, created_at=datetime(2024, 1, 1))
        sync_draft_workflow = Mock(return_value=workflow)
        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda *, session_maker: SimpleNamespace(sync_draft_workflow=sync_draft_workflow),
        )
        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            data=json.dumps({"graph": graph, "features": {}, "hash": "current-hash", **confirmation}),
            content_type=content_type,
        ):
            response = handler(api, _account(), sqlite_session, app_model=_workflow_app())

        assert response["result"] == "success"
        assert response["hash"] == "next-hash"
        sync_draft_workflow.assert_called_once()
        assert sync_draft_workflow.call_args.kwargs["graph"] == graph
        assert sync_draft_workflow.call_args.kwargs["unique_hash"] == "current-hash"

    @staticmethod
    @pytest.mark.parametrize("content_type", ["application/json", "text/plain"])
    def test_sync_draft_workflow_force_does_not_bypass_hash_conflict(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        content_type: str,
    ) -> None:
        sync_draft_workflow = Mock(side_effect=workflow_module.WorkflowHashNotEqualError())
        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda *, session_maker: SimpleNamespace(sync_draft_workflow=sync_draft_workflow),
        )
        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            data=json.dumps({"graph": {"nodes": [], "edges": []}, "features": {}, "hash": "stale-hash", "force": True}),
            content_type=content_type,
        ):
            with pytest.raises(DraftWorkflowNotSync) as exc:
                handler(api, _account(), sqlite_session, app_model=_workflow_app())

        assert exc.value.code == 409
        sync_draft_workflow.assert_called_once()
        assert sync_draft_workflow.call_args.kwargs["unique_hash"] == "stale-hash"

    @staticmethod
    @pytest.mark.parametrize("content_type", ["application/json", "text/plain"])
    @pytest.mark.parametrize("force", ["true", 1, None], ids=["string", "integer", "null"])
    def test_sync_draft_workflow_rejects_non_boolean_force(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        content_type: str,
        force: str | int | None,
    ) -> None:
        workflow_service = Mock()
        monkeypatch.setattr(workflow_module, "WorkflowService", workflow_service)
        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            data=json.dumps({"graph": {"nodes": [], "edges": []}, "features": {}, "force": force}),
            content_type=content_type,
        ):
            if content_type == "application/json":
                with pytest.raises(ValidationError, match="Input should be a valid boolean"):
                    handler(api, _account(), sqlite_session, app_model=_workflow_app())
            else:
                response, status = raised_error(
                    lambda: handler(api, _account(), sqlite_session, app_model=_workflow_app())
                )
                assert status == 400
                assert response["message"] == "Invalid JSON data"

        workflow_service.assert_not_called()

    @staticmethod
    def test_sync_draft_workflow_passes_environment_patch(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
    ) -> None:
        workflow = _make_workflow(updated_at=None, created_at=datetime(2024, 1, 1))
        patched_variable = StringVariable(
            id="env-model",
            name="shared_model",
            value="model",
            selector=["env", "shared_model"],
        )
        build_environment_variable = Mock(return_value=patched_variable)
        sync_draft_workflow = Mock(return_value=workflow)
        monkeypatch.setattr(
            workflow_module.variable_factory,
            "build_environment_variable_from_mapping",
            build_environment_variable,
        )
        workflow_service = WorkflowService(session_maker=sqlite_session_factory)
        monkeypatch.setattr(workflow_service, "sync_draft_workflow", sync_draft_workflow)

        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)
        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            json={
                "graph": {},
                "features": {},
                "hash": "current-hash",
                "environment_variable_patch": {
                    "environment_variables": [
                        {
                            "id": "env-model",
                            "name": "shared_model",
                            "value": "model",
                            "value_type": "string",
                        }
                    ],
                    "deleted_environment_variable_ids": ["env-old"],
                },
            },
        ):
            response = handler(
                api, _account(), sqlite_session, app_model=_workflow_app(), workflow_service=workflow_service
            )

        assert response["result"] == "success"
        assert sync_draft_workflow.call_args.kwargs["preserve_environment_variables"] is True
        assert sync_draft_workflow.call_args.kwargs["environment_variable_upserts"] == [patched_variable]
        assert sync_draft_workflow.call_args.kwargs["deleted_environment_variable_ids"] == ["env-old"]
        build_environment_variable.assert_called_once()

    @staticmethod
    def test_sync_draft_workflow_rejects_overlapping_environment_patch_ids() -> None:
        with pytest.raises(ValidationError, match="cannot be upserted and deleted"):
            workflow_module.SyncDraftWorkflowPayload.model_validate(
                {
                    "graph": {},
                    "features": {},
                    "environment_variable_patch": {
                        "environment_variables": [{"id": "env-model"}],
                        "deleted_environment_variable_ids": ["env-model"],
                    },
                }
            )

    @staticmethod
    def test_sync_draft_workflow_rejects_legacy_environment_variables() -> None:
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            workflow_module.SyncDraftWorkflowPayload.model_validate(
                {
                    "graph": {},
                    "features": {},
                    "environment_variables": [],
                }
            )

    @staticmethod
    @pytest.mark.parametrize(
        ("draft_hash", "service_error", "http_error"),
        [
            ("stale", workflow_module.WorkflowHashNotEqualError(), DraftWorkflowNotSync),
            (None, workflow_module.WorkflowDraftInitializationBusyError(), ServiceUnavailable),
        ],
        ids=["stale-hash", "initialization-busy"],
    )
    def test_sync_draft_workflow_reports_save_conflicts(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        draft_hash: str | None,
        service_error: Exception,
        http_error: type[HTTPException],
    ) -> None:
        def _raise(*_args: object, **_kwargs: object) -> NoReturn:
            raise service_error

        workflow_service = WorkflowService(session_maker=sqlite_session_factory)
        monkeypatch.setattr(workflow_service, "sync_draft_workflow", _raise)

        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            json={"graph": {}, "features": {}, "hash": draft_hash},
        ):
            with pytest.raises(http_error):
                handler(api, _account(), sqlite_session, app_model=_workflow_app(), workflow_service=workflow_service)

    @staticmethod
    def test_sync_draft_workflow_hash_mismatch(
        app: Flask, sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        """A stale client hash must abort the real sync before the persisted draft is touched.

        Passes a real ``WorkflowService`` bound to ``sqlite_session_factory`` and the real
        ``sqlite_session`` directly into the handler, so ``get_draft_workflow_for_update`` and the
        hash comparison run against a real draft row without patching ``db``.
        Postcondition: ``DraftWorkflowNotSync`` (409) caused by the service's own
        ``WorkflowHashNotEqualError``, and the stored graph still equals what was persisted.
        """
        app_model = _workflow_app()
        draft = _make_workflow()
        draft.version = Workflow.VERSION_DRAFT
        persisted_graph = draft.graph
        sqlite_session.add_all([make_tenant(tenant_id=app_model.tenant_id), app_model, _account(), draft])
        sqlite_session.commit()

        workflow_service = WorkflowService(session_maker=sqlite_session_factory)
        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)
        incoming_graph: dict[str, object] = {
            "nodes": [{"id": "start", "data": {"type": "start"}}],
            "edges": [],
        }

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            json={"graph": incoming_graph, "features": {}, "hash": "stale-hash"},
        ):
            with pytest.raises(DraftWorkflowNotSync) as exc:
                handler(api, _account(), sqlite_session, app_model=app_model, workflow_service=workflow_service)

        assert exc.value.code == 409
        assert isinstance(exc.value.__cause__, workflow_module.WorkflowHashNotEqualError)
        sqlite_session.expire_all()
        persisted_draft = sqlite_session.get(Workflow, draft.id)
        assert persisted_draft is not None
        assert persisted_draft.graph == persisted_graph

    @staticmethod
    @pytest.mark.parametrize(
        ("variable_mapping", "description"),
        [
            (
                {"name": "topic", "description": "x" * 256},
                "description of variable 'topic' is too long (max 255 characters)",
            ),
            ({"name": "topic"}, "missing value type"),
            ({"name": "topic", "value_type": "string"}, "missing value"),
        ],
        ids=["description-too-long", "missing-value-type", "missing-value"],
    )
    def test_sync_draft_workflow_variable_validation_error(
        app: Flask,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        variable_mapping: dict[str, str],
        description: str,
    ) -> None:
        """Real conversation-variable validation must reject the payload before any draft write.

        ``DraftWorkflowApi.post`` builds the variables with the real ``variable_factory``, which raises
        ``VariableError`` for an over-long description or an incomplete mapping; the endpoint maps that
        to ``InvalidArgumentError``. A real ``WorkflowService`` bound to ``sqlite_session_factory`` and
        the real ``sqlite_session`` are passed directly, so nothing is patched.
        Postcondition: HTTP 400 whose description is the factory's own message, caused by ``VariableError``,
        and no draft row exists because validation runs ahead of ``sync_draft_workflow``.
        """
        app_model = _workflow_app()
        sqlite_session.add_all([make_tenant(tenant_id=app_model.tenant_id), app_model, _account()])
        sqlite_session.commit()

        workflow_service = WorkflowService(session_maker=sqlite_session_factory)
        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft",
            method="POST",
            json={"graph": {}, "features": {}, "hash": "h", "conversation_variables": [variable_mapping]},
        ):
            with pytest.raises(InvalidArgumentError) as exc:
                handler(api, _account(), sqlite_session, app_model=app_model, workflow_service=workflow_service)

        assert exc.value.code == 400
        assert exc.value.description == description
        assert isinstance(exc.value.__cause__, workflow_module.VariableError)
        assert sqlite_session.scalar(select(Workflow).where(Workflow.app_id == app_model.id)) is None, (
            "variable validation must run before the service writes a draft"
        )

    @staticmethod
    def test_restore_published_workflow_to_draft_success(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        workflow = _make_workflow(updated_at=None, created_at=datetime(2024, 1, 1))

        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(restore_published_workflow_to_draft=lambda **_kwargs: workflow),
        )

        api = workflow_module.DraftWorkflowRestoreApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/published-workflow/restore",
            method="POST",
        ):
            response = handler(
                api,
                _account(),
                app_model=_workflow_app(tenant_id="tenant-1"),
                workflow_id="published-workflow",
            )

        assert response["result"] == "success"
        assert response["hash"] == workflow.unique_hash

    @staticmethod
    def test_restore_published_workflow_to_draft_not_found(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(
                restore_published_workflow_to_draft=lambda **_kwargs: (_ for _ in ()).throw(
                    workflow_module.WorkflowNotFoundError("Workflow not found")
                )
            ),
        )

        api = workflow_module.DraftWorkflowRestoreApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/published-workflow/restore",
            method="POST",
        ):
            with pytest.raises(NotFound):
                handler(
                    api,
                    _account(),
                    app_model=_workflow_app(tenant_id="tenant-1"),
                    workflow_id="published-workflow",
                )

    @staticmethod
    def test_restore_published_workflow_to_draft_returns_400_for_draft_source(
        app: Flask, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(
                restore_published_workflow_to_draft=lambda **_kwargs: (_ for _ in ()).throw(
                    workflow_module.IsDraftWorkflowError(
                        "Cannot use draft workflow version. Workflow ID: draft-workflow. "
                        "Please use a published workflow version or leave workflow_id empty."
                    )
                )
            ),
        )

        api = workflow_module.DraftWorkflowRestoreApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/draft-workflow/restore",
            method="POST",
        ):
            with pytest.raises(HTTPException) as exc:
                handler(
                    api,
                    _account(),
                    app_model=_workflow_app(tenant_id="tenant-1"),
                    workflow_id="draft-workflow",
                )

        assert exc.value.code == 400
        assert exc.value.description == workflow_module.RESTORE_SOURCE_WORKFLOW_MUST_BE_PUBLISHED_MESSAGE

    @staticmethod
    def test_restore_published_workflow_to_draft_returns_400_for_invalid_structure(
        app: Flask, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(
                restore_published_workflow_to_draft=lambda **_kwargs: (_ for _ in ()).throw(
                    ValueError("invalid workflow graph")
                )
            ),
        )

        api = workflow_module.DraftWorkflowRestoreApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/workflows/published-workflow/restore",
            method="POST",
        ):
            with pytest.raises(HTTPException) as exc:
                handler(
                    api,
                    _account(),
                    app_model=_workflow_app(tenant_id="tenant-1"),
                    workflow_id="published-workflow",
                )

        assert exc.value.code == 400
        assert exc.value.description == "invalid workflow graph"

    @staticmethod
    def test_get_published_workflows_uses_the_request_session(
        app: Flask, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        api = workflow_module.PublishedAllWorkflowApi()
        handler = inspect.unwrap(api.get)
        workflow = _make_workflow()
        sqlite_session.add_all([_account(), workflow])
        sqlite_session.commit()

        def get_all_published_workflow(
            *,
            session: Session,
            app_model: _workflow_App,
            page: int,
            limit: int,
            user_id: str | None,
            named_only: bool = False,
            include_draft: bool = True,
        ) -> tuple[list[Workflow], bool]:
            assert session is sqlite_session
            return [workflow], False

        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(get_all_published_workflow=get_all_published_workflow),
        )

        with app.test_request_context(
            "/apps/app/workflows",
            method="GET",
            query_string={"page": 1, "limit": 10, "user_id": "", "named_only": "false"},
        ):
            query = workflow_module.WorkflowListQuery.model_validate(
                {"page": "1", "limit": "10", "user_id": "", "named_only": "false"}
            )
            response = handler(api, query, sqlite_session, _account(), app_model=_workflow_app())

        assert response["items"][0]["id"] == "workflow-1"
        assert response["page"] == 1
        assert response["limit"] == 10
        assert response["has_more"] is False

    @staticmethod
    def test_draft_workflow_get_serializes_response_model(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        workflow = _make_workflow()
        sqlite_session.add_all([_account(), workflow])
        sqlite_session.commit()
        monkeypatch.setattr(
            workflow_module, "WorkflowService", lambda: SimpleNamespace(get_draft_workflow=lambda **_kwargs: workflow)
        )

        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.get)

        response = handler(api, sqlite_session, app_model=_workflow_app())

        assert response["id"] == "workflow-1"
        assert response["graph"] == {"nodes": [], "edges": []}
        assert response["features"] == {"file_upload": {"enabled": False}}
        assert response["hash"] == workflow.unique_hash
        assert response["created_by"] == {"id": "user-1", "name": "Alice", "email": "alice@example.com"}
        assert response["updated_by"] is None
        assert response["created_at"] == int(datetime(2024, 1, 1, 12, 0, 0).timestamp())
        assert response["updated_at"] == int(datetime(2024, 1, 1, 12, 1, 0).timestamp())
        assert response["environment_variables"] == [
            {
                "id": "env-1",
                "name": "API_KEY",
                "value": encrypter.full_mask_token(),
                "value_type": "secret",
                "description": "API key",
            }
        ]
        assert response["conversation_variables"] == [
            {
                "id": "conv-1",
                "name": "topic",
                "value": "hello",
                "value_type": "string",
                "description": "Topic",
            }
        ]
        assert response["rag_pipeline_variables"] == [
            {
                "label": "Query",
                "variable": "query",
                "type": "text-input",
                "belong_to_node_id": "shared",
                "max_length": 0,
                "required": False,
                "unit": "",
                "default_value": "",
                "options": [],
                "placeholder": "",
                "tooltips": "",
                "allowed_file_types": ["custom"],
                "allowed_file_extensions": [".pdf"],
                "allowed_file_upload_methods": ["local_file"],
            }
        ]

    @staticmethod
    def test_published_workflow_get_uses_session_aware_response_source(sqlite_session: Session) -> None:
        workflow = _make_workflow()
        app_model = _workflow_app()
        app_model.workflow_id = workflow.id
        sqlite_session.add_all([_account(), app_model, workflow])
        sqlite_session.commit()

        api = workflow_module.PublishedWorkflowApi()
        handler = inspect.unwrap(api.get)

        response = handler(api, sqlite_session, app_model=app_model)

        assert response["id"] == "workflow-1"
        assert response["created_by"] == {"id": "user-1", "name": "Alice", "email": "alice@example.com"}
        assert response["updated_by"] is None
        assert response["tool_published"] is False

    @staticmethod
    @pytest.mark.parametrize("workflow_id", [None, "missing-workflow"])
    def test_published_workflow_get_returns_none_when_absent(
        sqlite_session: Session,
        workflow_id: str | None,
    ) -> None:
        app_model = _workflow_app()
        app_model.workflow_id = workflow_id
        sqlite_session.add(app_model)
        sqlite_session.commit()

        api = workflow_module.PublishedWorkflowApi()
        handler = inspect.unwrap(api.get)

        assert handler(api, sqlite_session, app_model=app_model) is None

    @staticmethod
    def test_pipeline_variable_response_accepts_legacy_file_field_names() -> None:
        response = workflow_module.PipelineVariableResponse.model_validate(
            {
                "label": "Query",
                "variable": "query",
                "type": "single-file",
                "belong_to_node_id": "shared",
                "max_length": 0,
                "required": False,
                "unit": "",
                "default_value": "",
                "options": [],
                "placeholder": "",
                "tooltips": "",
                "allowed_file_types": [],
                "allow_file_extension": [".txt"],
                "allow_file_upload_methods": ["remote_url"],
            }
        ).model_dump(mode="json")

        assert response["allowed_file_extensions"] == [".txt"]
        assert response["allowed_file_upload_methods"] == ["remote_url"]

    @staticmethod
    def test_pipeline_variable_response_accepts_explicit_null_optional_fields() -> None:
        pipeline_variable = RAGPipelineVariable.model_validate(
            {
                "label": "Query",
                "variable": "query",
                "type": "text-input",
                "belong_to_node_id": "shared",
                "max_length": None,
                "unit": None,
                "default_value": None,
                "options": None,
                "placeholder": None,
                "tooltips": None,
                "allowed_file_types": None,
                "allowed_file_extensions": None,
                "allowed_file_upload_methods": None,
            }
        ).model_dump(mode="json")

        response = workflow_module.PipelineVariableResponse.model_validate(pipeline_variable).model_dump(mode="json")

        assert response["max_length"] is None
        assert response["allowed_file_types"] is None
        assert response["allowed_file_extensions"] is None
        assert response["allowed_file_upload_methods"] is None

    @staticmethod
    def test_workflow_response_masks_secret_environment_variables(sqlite_session: Session) -> None:
        workflow = _make_workflow(
            environment_variables=[
                SecretVariable(id="env-secret", name="API_KEY", value="plain-token", selector=["env", "API_KEY"]),
                StringVariable(id="env-string", name="REGION", value="us-east-1", selector=["env", "REGION"]),
            ]
        )
        sqlite_session.add_all([_account(), workflow])
        sqlite_session.commit()

        response = workflow_module.WorkflowResponse.model_validate(
            workflow_module.WorkflowResponseSource(workflow, session=sqlite_session),
            from_attributes=True,
        ).model_dump(mode="json")

        assert response["environment_variables"] == [
            {
                "id": "env-secret",
                "name": "API_KEY",
                "value": encrypter.full_mask_token(),
                "value_type": "secret",
                "description": "",
            },
            {
                "id": "env-string",
                "name": "REGION",
                "value": "us-east-1",
                "value_type": "string",
                "description": "",
            },
        ]

    @staticmethod
    def test_workflow_response_preserves_llm_environment_variable_type(sqlite_session: Session) -> None:
        workflow = _make_workflow(
            environment_variables=[
                LLMEnvironmentVariable(
                    id="env-llm",
                    name="for_summarize",
                    value={"provider": "provider", "name": "model", "mode": "chat"},
                    selector=["env", "for_summarize"],
                )
            ]
        )
        sqlite_session.add_all([_account(), workflow])
        sqlite_session.commit()

        response = workflow_module.WorkflowResponse.model_validate(
            workflow_module.WorkflowResponseSource(workflow, session=sqlite_session),
            from_attributes=True,
        ).model_dump(mode="json")

        assert response["environment_variables"] == [
            {
                "id": "env-llm",
                "name": "for_summarize",
                "value": {"provider": "provider", "name": "model", "mode": "chat"},
                "value_type": "llm",
                "description": "",
            }
        ]

    @staticmethod
    def test_workflow_response_rejects_invalid_environment_variable_dict(sqlite_session: Session) -> None:
        workflow = _make_workflow(environment_variables=[])
        invalid_variable: EnvironmentVariableMappingDict = {"value_type": "not-a-segment-type"}
        # Store an undecoded payload to exercise the response's read-time validation.
        workflow._environment_variables = json.dumps({"0": invalid_variable})
        sqlite_session.add_all([_account(), workflow])
        sqlite_session.commit()
        sqlite_session.refresh(workflow, ["_environment_variables"])

        with pytest.raises(ValidationError) as exc:
            workflow_module.WorkflowResponse.model_validate(
                workflow_module.WorkflowResponseSource(workflow, session=sqlite_session),
                from_attributes=True,
            )

        assert [error["loc"] for error in exc.value.errors()] == [("environment_variables",)]

    @staticmethod
    def test_draft_workflow_get_not_found(monkeypatch: pytest.MonkeyPatch, unbound_session: Session) -> None:
        monkeypatch.setattr(
            workflow_module, "WorkflowService", lambda: SimpleNamespace(get_draft_workflow=lambda **_k: None)
        )

        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.get)

        with pytest.raises(DraftWorkflowNotExist):
            handler(api, unbound_session, app_model=_workflow_app())

    @staticmethod
    def test_draft_workflow_get_projects_agent_node_job_to_graph(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        workflow = _make_workflow(
            graph_dict={
                "nodes": [
                    {
                        "id": "agent-node",
                        "data": {
                            "type": "agent",
                            "version": "2",
                            "agent_node_kind": "dify_agent",
                        },
                    }
                ],
                "edges": [],
            }
        )
        sqlite_session.add_all([_account(), workflow])
        sqlite_session.commit()

        # Seed a real binding row and let the production projection run. The node-job shape is
        # defined by product models (`WorkflowNodeJobConfig` / `DeclaredOutputConfig`), so the
        # expected projection is derived from those models rather than an ad hoc dict.
        job_config = WorkflowNodeJobConfig(
            workflow_prompt="Summarize it.",
            declared_outputs=[DeclaredOutputConfig(name="summary", type=DeclaredOutputType.STRING)],
        )
        binding = WorkflowAgentNodeBinding(
            tenant_id=workflow.tenant_id,
            app_id=workflow.app_id,
            workflow_id=workflow.id,
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            node_job_config=job_config,
        )
        sqlite_session.add(binding)
        sqlite_session.commit()

        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(get_draft_workflow=lambda **_k: workflow),
        )

        api = workflow_module.DraftWorkflowApi()
        handler = inspect.unwrap(api.get)

        response = handler(api, sqlite_session, app_model=_workflow_app())

        expected_graph: dict[str, object] = {
            "nodes": [
                {
                    "id": "agent-node",
                    "data": {
                        "type": "agent",
                        "version": "2",
                        "agent_node_kind": "dify_agent",
                        "agent_binding": {
                            "binding_type": WorkflowAgentBindingType.ROSTER_AGENT.value,
                            "agent_id": None,
                            "current_snapshot_id": None,
                        },
                        "agent_task": job_config.workflow_prompt,
                        # Session policy fields are projected by the production projection as well.
                        "continue_agent_session": job_config.continue_agent_session,
                        "agent_session_generation": job_config.session_generation,
                        "agent_output_routes": job_config.output_routes.model_dump(mode="json"),
                        "agent_declared_outputs": [
                            output.model_dump(mode="json") for output in job_config.declared_outputs
                        ],
                    },
                }
            ],
            "edges": [],  # the projected graph keeps the same shape as the stored one
        }
        assert response["graph"] == expected_graph

    @staticmethod
    def test_advanced_chat_run_conversation_not_exists(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        unbound_session: Session,
        account_application_services: ApplicationServices,
    ) -> None:
        def raise_conversation_not_exists(**_kwargs: object) -> None:
            raise workflow_module.services.errors.conversation.ConversationNotExistsError()

        monkeypatch.setattr(workflow_module, "application_services", lambda: account_application_services)
        monkeypatch.setattr(account_application_services.app_generation, "generate", raise_conversation_not_exists)

        api = workflow_module.AdvancedChatDraftWorkflowRunApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/app/advanced-chat/workflows/draft/run",
            method="POST",
            json={"inputs": {}},
        ):
            payload = workflow_module.AdvancedChatWorkflowRunPayload.model_validate({"inputs": {}})
            with pytest.raises(NotFound):
                handler(api, payload, unbound_session, _account(), app_model=_workflow_app())

    @staticmethod
    @pytest.mark.parametrize(
        ("resource", "payload_model", "payload"),
        [
            (
                workflow_module.DraftWorkflowTriggerRunApi,
                workflow_module.DraftWorkflowTriggerRunPayload,
                {"node_id": "node-1"},
            ),
            (
                workflow_module.DraftWorkflowTriggerRunAllApi,
                workflow_module.DraftWorkflowTriggerRunAllPayload,
                {"node_ids": ["node-1"]},
            ),
        ],
    )
    def test_trigger_run_loads_draft_with_request_session(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        unbound_session: Session,
        resource: type,
        payload_model: type,
        payload: dict[str, object],
    ) -> None:
        get_draft_workflow = Mock(return_value=None)
        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(get_draft_workflow=get_draft_workflow),
        )
        session = unbound_session
        app_model = _workflow_app(app_id="app-1")
        handler = inspect.unwrap(resource.post)

        with app.test_request_context("/", method="POST", json=payload):
            with pytest.raises(ValueError, match="Workflow not found"):
                handler(
                    resource(),
                    payload_model.model_validate(payload),
                    session,
                    _account(),
                    app_model,
                )

        get_draft_workflow.assert_called_once_with(app_model, session=session)

    @staticmethod
    def test_workflow_online_users_filters_inaccessible_workflow(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        unbound_session: Session,
        account_application_services: ApplicationServices,
    ) -> None:
        app_id_1 = "11111111-1111-1111-1111-111111111111"
        app_id_2 = "22222222-2222-2222-2222-222222222222"
        current_avatar_urls = {
            "u-1": "https://console.example.com/accounts/u-1/avatar-1",
            "u-2": "https://console.example.com/accounts/u-2/avatar-2",
        }
        resolve_current_avatars = mocker.patch.object(
            account_application_services.accounts.avatar,
            "resolve_current_for_accounts",
            return_value=current_avatar_urls,
        )
        queries: list[tuple[list[str], str, Session]] = []
        actors: list[tuple[str, str]] = []

        class WorkflowQueries:
            def get_tenant_app_maintainers(
                self, app_ids: list[str], tenant_id: str, *, session: Session
            ) -> dict[str, str]:
                queries.append((app_ids, tenant_id, session))
                return {app_id_1: "owner-1", app_id_2: "owner-2"}

        def resolve_access(tenant_id: str, account_id: str) -> AppAccessFilter:
            actors.append((tenant_id, account_id))
            return AppAccessFilter(accessible_app_ids={app_id_1})

        monkeypatch.setattr(workflow_module, "WorkflowService", WorkflowQueries)
        monkeypatch.setattr(workflow_module, "resolve_app_access_filter", resolve_access)
        apply_config_overrides(monkeypatch, RBAC_ENABLED=True)
        monkeypatch.setattr(workflow_module, "application_services", lambda: account_application_services)
        monkeypatch.setattr(workflow_module.session_factory, "create_session", lambda: nullcontext(unbound_session))

        redis_result = [
            {
                b"sid-1": json.dumps(
                    {
                        "user_id": "u-1",
                        "username": "Alice",
                        "avatar": "avatar-file-id",
                        "sid": "sid-1",
                    }
                ),
                b"sid-malformed": json.dumps({"avatar": "avatar-file-id", "sid": "sid-malformed"}),
                b"sid-invalid-avatar": json.dumps(
                    {
                        "user_id": "u-2",
                        "username": "Bob",
                        "avatar": {"file_id": "avatar-file-id"},
                    }
                ),
                b"sid-invalid-user-id": json.dumps(
                    {
                        "user_id": 42,
                        "username": "Carol",
                        "avatar": "avatar-file-id",
                    }
                ),
                b"sid-invalid-username": json.dumps(
                    {
                        "user_id": "u-4",
                        "username": ["Dave"],
                        "avatar": "avatar-file-id",
                    }
                ),
            }
        ]
        redis_keys: list[str] = []
        pipeline_transactions: list[bool] = []
        executions: list[bool] = []

        class PresencePipeline:
            def hgetall(self, key: str) -> None:
                redis_keys.append(key)

            def execute(self) -> list[dict[bytes, str]]:
                executions.append(True)
                return redis_result

        def pipeline(*, transaction: bool) -> PresencePipeline:
            pipeline_transactions.append(transaction)
            return PresencePipeline()

        monkeypatch.setattr(workflow_module.redis_client, "pipeline", pipeline)

        api = workflow_module.WorkflowOnlineUsersApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/workflows/online-users",
            method="POST",
            json={"app_ids": [app_id_1, app_id_2]},
        ):
            args = workflow_module.WorkflowOnlineUsersPayload.model_validate({"app_ids": [app_id_1, app_id_2]})
            actor = _account()
            actor.id = "account-1"
            response = handler(api, args, "tenant-1", actor)

        assert response == {
            "data": [
                {
                    "app_id": app_id_1,
                    "users": [
                        {
                            "user_id": "u-1",
                            "username": "Alice",
                            "avatar": current_avatar_urls["u-1"],
                        },
                        {
                            "user_id": "u-2",
                            "username": "Bob",
                            "avatar": current_avatar_urls["u-2"],
                        },
                    ],
                }
            ]
        }
        assert pipeline_transactions == [False]
        assert redis_keys == [f"{workflow_module.WORKFLOW_ONLINE_USERS_PREFIX}{app_id_1}"]
        assert executions == [True]
        resolve_current_avatars.assert_called_once_with(account_ids=("u-1", "u-2"))
        assert queries == [([app_id_1, app_id_2], "tenant-1", unbound_session)]
        assert actors == [("tenant-1", "account-1")]

    @staticmethod
    def test_workflow_online_users_batches_redis_reads(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        app_ids = [f"wf-{index}" for index in range(workflow_module.WORKFLOW_ONLINE_USERS_REDIS_BATCH_SIZE + 1)]
        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(
                get_tenant_app_maintainers=lambda app_ids, tenant_id, session: dict.fromkeys(app_ids)
            ),
        )
        apply_config_overrides(monkeypatch, RBAC_ENABLED=False)
        monkeypatch.setattr(workflow_module.session_factory, "create_session", lambda: nullcontext(Mock()))

        batch_size = workflow_module.WORKFLOW_ONLINE_USERS_REDIS_BATCH_SIZE
        empty_entry: WorkflowOnlineUsersHash = {}
        first_pipeline = Mock()
        first_pipeline.execute.return_value = [empty_entry for _ in range(batch_size)]
        second_pipeline = Mock()
        second_pipeline.execute.return_value = [empty_entry]
        redis_pipeline_factory = Mock(side_effect=[first_pipeline, second_pipeline])
        monkeypatch.setattr(workflow_module.redis_client, "pipeline", redis_pipeline_factory)

        api = workflow_module.WorkflowOnlineUsersApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/workflows/online-users",
            method="POST",
            json={"app_ids": app_ids},
        ):
            args = workflow_module.WorkflowOnlineUsersPayload.model_validate({"app_ids": app_ids})
            response = handler(api, args, "tenant-1", SimpleNamespace(id="account-1"))

        assert len(response["data"]) == len(app_ids)
        assert redis_pipeline_factory.call_count == 2
        assert first_pipeline.hgetall.call_count == workflow_module.WORKFLOW_ONLINE_USERS_REDIS_BATCH_SIZE
        assert second_pipeline.hgetall.call_count == 1

    @staticmethod
    def test_workflow_online_users_keeps_all_users_after_avatar_resolution_failure(
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        unbound_session: Session,
        account_application_services: ApplicationServices,
    ) -> None:
        app_id = "11111111-1111-1111-1111-111111111111"
        resolve_current_avatars = mocker.patch.object(
            account_application_services.accounts.avatar,
            "resolve_current_for_accounts",
            side_effect=RuntimeError("avatar lookup failed"),
        )
        monkeypatch.setattr(workflow_module, "application_services", lambda: account_application_services)

        class WorkflowQueries:
            def get_tenant_app_maintainers(
                self, app_ids: list[str], tenant_id: str, *, session: Session
            ) -> dict[str, str | None]:
                assert tenant_id == "tenant-1"
                assert session is unbound_session
                return dict.fromkeys(app_ids)

        monkeypatch.setattr(workflow_module, "WorkflowService", WorkflowQueries)
        apply_config_overrides(monkeypatch, RBAC_ENABLED=False)
        monkeypatch.setattr(workflow_module.session_factory, "create_session", lambda: nullcontext(unbound_session))

        pipeline_factory = mocker.patch.object(workflow_module.redis_client, "pipeline")
        pipeline_factory.return_value.execute.return_value = [
            {
                b"sid-1": json.dumps({"user_id": "user-1", "username": "Alice", "avatar": "avatar-file-id-1"}),
                b"sid-2": json.dumps({"user_id": "user-2", "username": "Bob", "avatar": "avatar-file-id-2"}),
            }
        ]

        api = workflow_module.WorkflowOnlineUsersApi()
        handler = inspect.unwrap(api.post)
        with app.test_request_context(
            "/apps/workflows/online-users",
            method="POST",
            json={"app_ids": [app_id]},
        ):
            args = workflow_module.WorkflowOnlineUsersPayload.model_validate({"app_ids": [app_id]})
            actor = _account()
            actor.id = "account-1"
            response = handler(api, args, "tenant-1", actor)

        assert response == {
            "data": [
                {
                    "app_id": app_id,
                    "users": [
                        {"user_id": "user-1", "username": "Alice", "avatar": None},
                        {"user_id": "user-2", "username": "Bob", "avatar": None},
                    ],
                }
            ]
        }
        resolve_current_avatars.assert_called_once_with(account_ids=("user-1", "user-2"))
        pipeline_factory.assert_called_once_with(transaction=False)

    @staticmethod
    def test_workflow_online_users_rejects_excessive_workflow_ids(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        get_tenant_app_maintainers = Mock(return_value={})
        monkeypatch.setattr(
            workflow_module,
            "WorkflowService",
            lambda: SimpleNamespace(get_tenant_app_maintainers=get_tenant_app_maintainers),
        )

        excessive_ids = [f"wf-{index}" for index in range(workflow_module.MAX_WORKFLOW_ONLINE_USERS_REQUEST_IDS + 1)]

        api = workflow_module.WorkflowOnlineUsersApi()
        handler = inspect.unwrap(api.post)

        with app.test_request_context(
            "/apps/workflows/online-users",
            method="POST",
            json={"app_ids": excessive_ids},
        ):
            args = workflow_module.WorkflowOnlineUsersPayload.model_validate({"app_ids": excessive_ids})
            with pytest.raises(HTTPException) as exc:
                handler(api, args, "tenant-1", SimpleNamespace(id="account-1"))

        assert exc.value.code == 400
        assert exc.value.description is not None
        assert "Maximum" in exc.value.description
        get_tenant_app_maintainers.assert_not_called()


"""Unit tests for convert-to-workflow endpoint."""


def _workflow_convert_api_app(app_id: str) -> _workflow_convert_api_App:
    return make_app(app_id=app_id, name=f"App {app_id}")


class TestWorkflowConvertApiCases:
    class TestConvertToWorkflowApi:
        @pytest.fixture
        def api(self) -> workflow_module.ConvertToWorkflowApi:
            return workflow_module.ConvertToWorkflowApi()

        def test_convert_to_workflow_attaches_permission_keys_when_rbac_enabled(
            self, api: ConvertToWorkflowApi, app: Flask, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            method = unwrap(api.post)
            new_app = _workflow_convert_api_app("new-app-1")

            monkeypatch.setattr(
                workflow_module,
                "WorkflowService",
                lambda: type("WorkflowServiceStub", (), {"convert_to_workflow": lambda self, **_kwargs: new_app})(),
            )
            monkeypatch.setattr(
                workflow_module,
                "get_app_permission_keys",
                lambda tenant_id, account_id, app_id: ["app.acl.view_layout", "app.acl.edit"],
            )

            with app.test_request_context(
                "/console/api/apps/app-1/convert-to-workflow",
                method="POST",
                json={},
            ):
                current_user = _workflow_convert_api_Account(name="Current user", email="user@example.com")
                current_user.id = "u1"
                response = method(
                    api,
                    workflow_module.ConvertToWorkflowPayload.model_validate({}),
                    current_tenant_id="tenant-1",
                    current_user=current_user,
                    app_model=_workflow_convert_api_app("app-1"),
                )

            assert response["new_app_id"] == "new-app-1"
            assert response["permission_keys"] == ["app.acl.view_layout", "app.acl.edit"]


class _CommunityMutationResource(Protocol):
    """Minimal shape shared by the evaluation-gated mutation resources.

    The concrete ``post`` methods declare decorator-injected parameters (``app_model``,
    ``current_user``) that the auth/edition guards supply at runtime. This protocol exposes only
    the zero-argument call the test exercises, so the intentional guard-rejection call type-checks
    without naming injected arguments.
    """

    def post(self) -> dict[str, str | int | None]: ...


@pytest.mark.parametrize("resource_class", [EvaluationPublishedWorkflowApi, WorkflowKindConvertApi])
def test_evaluation_workflow_mutations_reject_community(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    resource_class: type[_CommunityMutationResource],
) -> None:
    monkeypatch.setattr("controllers.console.wraps.FeatureService.is_evaluation_supported", lambda: False)

    with app.test_request_context(), pytest.raises(HTTPException) as exc_info:
        resource_class().post()

    assert exc_info.value.code == 404


def _make_account() -> _workflow_human_input_debug_api_Account:
    return make_account(
        account_id="account-123",
        name="tester",
        email="tester@example.com",
        role=TenantAccountRole.OWNER,
        tenant=make_tenant(tenant_id="tenant-123", name="Test tenant"),
    )


def _make_app(mode: AppMode) -> _workflow_human_input_debug_api_App:
    return _workflow_human_input_debug_api_App(
        id="app-123",
        tenant_id="tenant-123",
        name="Human input app",
        description="",
        mode=mode,
        icon_type=IconType.EMOJI,
        icon="robot",
        icon_background="#FFFFFF",
        enable_site=True,
        enable_api=True,
        max_active_requests=None,
    )


@dataclass(frozen=True)
class _PreviewCall:
    app_model: _workflow_human_input_debug_api_App
    account: _workflow_human_input_debug_api_Account
    node_id: str
    inputs: Mapping[str, object] | None
    session: Session


@dataclass(frozen=True)
class _SubmitCall:
    app_model: _workflow_human_input_debug_api_App
    account: _workflow_human_input_debug_api_Account
    node_id: str
    form_inputs: Mapping[str, object]
    inputs: Mapping[str, object] | None
    action: str
    session: Session


@dataclass(frozen=True)
class _DeliveryCall:
    app_model: _workflow_human_input_debug_api_App
    account: _workflow_human_input_debug_api_Account
    node_id: str
    delivery_method_id: str
    inputs: Mapping[str, object] | None
    session: Session


class _RecordingHumanInputService(WorkflowService):
    """Named fake that records human-input calls without touching the database.

    Subclassing the real service (rather than patching it) lets the endpoint receive a genuine
    object through its injectable ``workflow_service`` parameter. Only the three human-input
    methods are overridden; ``__init__`` skips the repository wiring the base constructor needs.
    """

    def __init__(self) -> None:
        self.preview_calls: list[_PreviewCall] = []
        self.submit_calls: list[_SubmitCall] = []
        self.delivery_calls: list[_DeliveryCall] = []
        self.sent_delivery_tests: list[PreparedHumanInputDeliveryTest] = []
        self.send_session_in_transaction: list[bool] = []
        self.preview_result: Mapping[str, object] = {}
        self.submit_result: Mapping[str, object] = {}
        self.delivery_error: Exception | None = None

    @override
    def get_human_input_form_preview(
        self,
        *,
        app_model: _workflow_human_input_debug_api_App,
        account: _workflow_human_input_debug_api_Account,
        node_id: str,
        inputs: Mapping[str, object] | None = None,
        session: Session,
    ) -> Mapping[str, object]:
        self.preview_calls.append(
            _PreviewCall(app_model=app_model, account=account, node_id=node_id, inputs=inputs, session=session)
        )
        return self.preview_result

    @override
    def submit_human_input_form_preview(
        self,
        *,
        app_model: _workflow_human_input_debug_api_App,
        account: _workflow_human_input_debug_api_Account,
        node_id: str,
        form_inputs: Mapping[str, object],
        inputs: Mapping[str, object] | None = None,
        action: str,
        session: Session,
    ) -> Mapping[str, object]:
        self.submit_calls.append(
            _SubmitCall(
                app_model=app_model,
                account=account,
                node_id=node_id,
                form_inputs=form_inputs,
                inputs=inputs,
                action=action,
                session=session,
            )
        )
        return self.submit_result

    @override
    def prepare_human_input_delivery_test(
        self,
        *,
        app_model: _workflow_human_input_debug_api_App,
        account: _workflow_human_input_debug_api_Account,
        node_id: str,
        delivery_method_id: str,
        inputs: Mapping[str, object] | None = None,
        session: Session,
    ) -> PreparedHumanInputDeliveryTest:
        self.delivery_calls.append(
            _DeliveryCall(
                app_model=app_model,
                account=account,
                node_id=node_id,
                delivery_method_id=delivery_method_id,
                inputs=inputs,
                session=session,
            )
        )
        if self.delivery_error is not None:
            raise self.delivery_error
        return PreparedHumanInputDeliveryTest(
            delivery_method=EmailDeliveryMethod(
                id=uuid.UUID(int=0),
                enabled=True,
                config=EmailDeliveryConfig(
                    recipients=EmailRecipients(include_bound_group=False, items=[]),
                    subject="subject",
                    body="body",
                ),
            ),
            context=DeliveryTestContext(
                tenant_id=app_model.tenant_id,
                app_id=app_model.id,
                node_id=node_id,
                node_title=None,
                rendered_content="",
            ),
        )

    @override
    def send_human_input_delivery_test(self, prepared: PreparedHumanInputDeliveryTest) -> None:
        self.sent_delivery_tests.append(prepared)
        self.send_session_in_transaction.append(self.delivery_calls[-1].session.in_transaction())


@dataclass
class PreviewCase:
    resource_cls: type
    path: str
    mode: AppMode


@dataclass
class SubmitCase:
    resource_cls: type
    path: str
    mode: AppMode


@dataclass
class DeliveryTestCase:
    resource_cls: type
    path: str
    mode: AppMode


class TestWorkflowHumanInputDebugApiCases:
    @staticmethod
    @pytest.mark.parametrize(
        "case",
        [
            PreviewCase(
                resource_cls=workflow_module.AdvancedChatDraftHumanInputFormPreviewApi,
                path="/console/api/apps/app-123/advanced-chat/workflows/draft/human-input/nodes/node-42/form/preview",
                mode=AppMode.ADVANCED_CHAT,
            ),
            PreviewCase(
                resource_cls=workflow_module.WorkflowDraftHumanInputFormPreviewApi,
                path="/console/api/apps/app-123/workflows/draft/human-input/nodes/node-42/form/preview",
                mode=AppMode.WORKFLOW,
            ),
        ],
    )
    def test_human_input_preview_delegates_to_service(app: Flask, case: PreviewCase, sqlite_session: Session) -> None:
        account = _make_account()
        app_model = _make_app(case.mode)

        preview_payload = {
            "form_id": "node-42",
            "node_id": "node-42",
            "node_title": "Human input",
            "form_content": "<div>example</div>",
            "inputs": [
                {"type": "paragraph", "output_variable_name": "topic", "default": None},
                {
                    "type": "select",
                    "output_variable_name": "choice",
                    "option_source": {"type": "constant", "selector": list[str](), "value": ["one", "two"]},
                },
                {
                    "type": "file",
                    "output_variable_name": "attachment",
                    "allowed_file_types": ["document"],
                    "allowed_file_extensions": list[str](),
                    "allowed_file_upload_methods": ["local_file", "remote_url"],
                },
                {
                    "type": "file-list",
                    "output_variable_name": "attachments",
                    "allowed_file_types": ["image"],
                    "allowed_file_extensions": list[str](),
                    "allowed_file_upload_methods": ["local_file"],
                    "number_limits": 0,
                },
            ],
            "actions": [{"id": "continue", "title": "Continue", "button_style": "default"}],
            "resolved_default_values": {"topic": ""},
        }
        service = _RecordingHumanInputService()
        service.preview_result = preview_payload

        with app.test_request_context(case.path, method="POST", json={"inputs": {"topic": "tech"}}):
            args = HumanInputFormPreviewPayload.model_validate({"inputs": {"topic": "tech"}})
            handler: Callable[..., object] = inspect.unwrap(case.resource_cls().post)
            response = handler(
                case.resource_cls(),
                args,
                account,
                sqlite_session,
                app_model,
                "node-42",
                workflow_service=service,
            )

        assert response == {
            **preview_payload,
            "display_in_ui": None,
            "form_token": None,
            "expiration_time": None,
        }
        assert service.preview_calls == [
            _PreviewCall(
                app_model=app_model,
                account=account,
                node_id="node-42",
                inputs={"topic": "tech"},
                session=sqlite_session,
            )
        ]

    @staticmethod
    @pytest.mark.parametrize(
        "case",
        [
            SubmitCase(
                resource_cls=workflow_module.AdvancedChatDraftHumanInputFormRunApi,
                path="/console/api/apps/app-123/advanced-chat/workflows/draft/human-input/nodes/node-99/form/run",
                mode=AppMode.ADVANCED_CHAT,
            ),
            SubmitCase(
                resource_cls=workflow_module.WorkflowDraftHumanInputFormRunApi,
                path="/console/api/apps/app-123/workflows/draft/human-input/nodes/node-99/form/run",
                mode=AppMode.WORKFLOW,
            ),
        ],
    )
    def test_human_input_submit_forwards_payload(app: Flask, case: SubmitCase, sqlite_session: Session) -> None:
        account = _make_account()
        app_model = _make_app(case.mode)

        result_payload = {"node_id": "node-99", "outputs": {"__rendered_content": "<p>done</p>"}, "action": "approve"}
        service = _RecordingHumanInputService()
        service.submit_result = result_payload

        with app.test_request_context(
            case.path,
            method="POST",
            json={"form_inputs": {"answer": "42"}, "inputs": {"#node-1.result#": "LLM output"}, "action": "approve"},
        ):
            args = HumanInputFormPreviewSubmitPayload.model_validate(
                {"form_inputs": {"answer": "42"}, "inputs": {"#node-1.result#": "LLM output"}, "action": "approve"}
            )
            handler: Callable[..., object] = inspect.unwrap(case.resource_cls().post)
            response = handler(
                case.resource_cls(),
                args,
                account,
                sqlite_session,
                app_model,
                "node-99",
                workflow_service=service,
            )

        assert response == result_payload
        assert service.submit_calls == [
            _SubmitCall(
                app_model=app_model,
                account=account,
                node_id="node-99",
                form_inputs={"answer": "42"},
                inputs={"#node-1.result#": "LLM output"},
                action="approve",
                session=sqlite_session,
            )
        ]

    @staticmethod
    @pytest.mark.parametrize(
        "case",
        [
            DeliveryTestCase(
                resource_cls=workflow_module.WorkflowDraftHumanInputDeliveryTestApi,
                path="/console/api/apps/app-123/workflows/draft/human-input/nodes/node-7/delivery-test",
                mode=AppMode.ADVANCED_CHAT,
            ),
            DeliveryTestCase(
                resource_cls=workflow_module.WorkflowDraftHumanInputDeliveryTestApi,
                path="/console/api/apps/app-123/workflows/draft/human-input/nodes/node-7/delivery-test",
                mode=AppMode.WORKFLOW,
            ),
        ],
    )
    def test_human_input_delivery_test_calls_service(
        app: Flask, case: DeliveryTestCase, sqlite_session: Session
    ) -> None:
        account = _make_account()
        app_model = _make_app(case.mode)

        service = _RecordingHumanInputService()

        with app.test_request_context(
            case.path,
            method="POST",
            json={"delivery_method_id": "delivery-123"},
        ):
            args = HumanInputDeliveryTestPayload.model_validate({"delivery_method_id": "delivery-123"})
            handler: Callable[..., object] = inspect.unwrap(case.resource_cls().post)
            response = handler(
                case.resource_cls(),
                args,
                account,
                sqlite_session,
                app_model,
                "node-7",
                workflow_service=service,
            )

        assert response == {}
        assert service.delivery_calls == [
            _DeliveryCall(
                app_model=app_model,
                account=account,
                node_id="node-7",
                delivery_method_id="delivery-123",
                inputs={},
                session=sqlite_session,
            )
        ]
        assert len(service.sent_delivery_tests) == 1
        assert service.send_session_in_transaction == [False]

    @staticmethod
    def test_human_input_delivery_test_maps_validation_error(app: Flask, sqlite_session: Session) -> None:
        account = _make_account()
        app_model = _make_app(AppMode.ADVANCED_CHAT)

        service = _RecordingHumanInputService()
        service.delivery_error = ValueError("bad delivery method")

        with app.test_request_context(
            "/console/api/apps/app-123/workflows/draft/human-input/nodes/node-1/delivery-test",
            method="POST",
            json={"delivery_method_id": "bad"},
        ):
            args = HumanInputDeliveryTestPayload.model_validate({"delivery_method_id": "bad"})
            resource = workflow_module.WorkflowDraftHumanInputDeliveryTestApi()
            handler: Callable[..., object] = inspect.unwrap(resource.post)
            with pytest.raises(ValueError, match="bad delivery method"):
                handler(
                    resource,
                    args,
                    account,
                    sqlite_session,
                    app_model,
                    "node-1",
                    workflow_service=service,
                )

    @staticmethod
    def test_human_input_preview_rejects_non_mapping(app: Flask) -> None:
        # The payload boundary rejects a non-mapping `inputs` before the handler runs. Exercise the
        # production validator directly rather than patching the auth guards to reach it.
        with app.test_request_context(
            "/console/api/apps/app-123/advanced-chat/workflows/draft/human-input/nodes/node-1/form/preview",
            method="POST",
            json={"inputs": ["not-a-dict"]},
        ):
            with pytest.raises(UnprocessableEntity):
                validate_request(HumanInputFormPreviewPayload)

    @staticmethod
    @pytest.mark.parametrize(
        "resource_cls",
        [
            workflow_module.DraftWorkflowApi,
            workflow_module.AdvancedChatDraftHumanInputFormPreviewApi,
            workflow_module.WorkflowDraftHumanInputFormPreviewApi,
            workflow_module.WorkflowDraftHumanInputDeliveryTestApi,
        ],
    )
    def test_rbac_guard_wraps_outside_with_session(resource_cls: type) -> None:
        layer = resource_cls.post
        rbac_depth: int | None = None
        session_depth: int | None = None
        depth = 0
        while True:
            if rbac_depth is None and RBAC_CHECKS_ATTR in layer.__dict__:
                rbac_depth = depth
            code = layer.__code__
            if session_depth is None and code.co_filename.replace("\\", "/").endswith("controllers/common/session.py"):
                session_depth = depth
            wrapped = layer.__dict__.get("__wrapped__")
            if wrapped is None:
                break
            layer = wrapped
            depth += 1

        assert rbac_depth is not None
        assert session_depth is not None
        assert rbac_depth < session_depth
