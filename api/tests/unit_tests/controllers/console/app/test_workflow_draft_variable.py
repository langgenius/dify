from collections.abc import Callable, Iterator
from datetime import datetime
from uuid import uuid4

import pytest
from flask import Flask, g
from flask_restx.swagger import Swagger
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app import workflow_draft_variable
from controllers.console.app.workflow_draft_variable import (
    VariableApi,
    VariableResetApi,
    WorkflowDraftVariableUpdatePayload,
)
from controllers.console.datasets.rag_pipeline.rag_pipeline_draft_variable import RagPipelineVariableResetApi
from controllers.console.snippets.snippet_workflow_draft_variable import SnippetVariableResetApi
from enums import DeploymentEdition, WorkflowKind
from enums.creator import CreatorUserRole
from extensions.ext_application_services import ApplicationServices
from extensions.ext_database import db
from fields.workflow_draft_variable_fields import WorkflowDraftVariableResponse
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.variables.segments import SecretSegment, Segment, StringSegment
from graphon.variables.types import SegmentType
from libs.external_api import ExternalApi
from models import App, AppMode
from models.account import TenantAccountRole
from models.dataset import Pipeline
from models.snippet import CustomizedSnippet
from models.workflow import (
    WorkflowDraftVariable,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowType,
)
from tests.helpers.unit.model_factories import make_account, make_app, make_tenant, make_workflow


@pytest.fixture
def reset_api(
    sqlite_engine: Engine, application_service_graph: ApplicationServices, config_overrides: Callable[..., None]
) -> Iterator[tuple[Flask, ExternalApi]]:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=True, RBAC_ENABLED=False)
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=sqlite_engine.url)
    db.init_app(app)
    app.extensions["application_services"] = application_service_graph
    editor = make_account(tenant=make_tenant(), role=TenantAccountRole.EDITOR)

    @app.before_request
    def authenticate() -> None:
        g._login_user = editor

    api = ExternalApi(app, prefix="/console/api")
    register_response_schema_models(api.default_namespace, WorkflowDraftVariableResponse)
    register_schema_models(api.default_namespace, WorkflowDraftVariableUpdatePayload)
    for route in console_ns.resources:
        if route.resource in (VariableApi, VariableResetApi, RagPipelineVariableResetApi, SnippetVariableResetApi):
            # Flask-RESTX writes its endpoint and media types onto the resource class.
            local_resource = type(route.resource.__name__, (route.resource,), {})
            api.add_resource(local_resource, *route.urls)
    yield app, api
    with app.app_context():
        db.engine.dispose()


@pytest.mark.parametrize(
    ("scope", "owner", "workflow_type", "kind"),
    [
        ("apps", make_app(app_id=str(uuid4()), mode=AppMode.WORKFLOW), WorkflowType.WORKFLOW, WorkflowKind.STANDARD),
        (
            "rag/pipelines",
            Pipeline(tenant_id="tenant-1", name="Pipeline"),
            WorkflowType.RAG_PIPELINE,
            WorkflowKind.STANDARD,
        ),
        (
            "snippets",
            CustomizedSnippet(tenant_id="tenant-1", name="Snippet", type="node"),
            WorkflowType.WORKFLOW,
            WorkflowKind.SNIPPET,
        ),
    ],
    ids=["app", "pipeline", "snippet"],
)
def test_secret_reset_preserves_edited_output(
    reset_api: tuple[Flask, ExternalApi],
    sqlite_session_factory: sessionmaker[Session],
    scope: str,
    owner: App | Pipeline | CustomizedSnippet,
    workflow_type: WorkflowType,
    kind: WorkflowKind,
) -> None:
    app, _ = reset_api
    workflow = make_workflow(
        app_id=owner.id,
        workflow_type=workflow_type,
        kind=kind,
        graph={"nodes": [{"id": "loop", "data": {"type": "loop", "title": "Loop"}}], "edges": []},
    )
    execution = WorkflowNodeExecutionModel(
        tenant_id=owner.tenant_id,
        app_id=owner.id,
        workflow_id=workflow.id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
        index=1,
        node_id="loop",
        node_type="loop",
        title="Loop",
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        outputs='{"credential": "examp************56"}',
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )
    variable = WorkflowDraftVariable.new_node_variable(
        app_id=owner.id,
        user_id="account-1",
        node_id="loop",
        name="credential",
        value=SecretSegment(value="temporary-debug-value"),
        node_execution_id=execution.id,
    )
    variable.last_edited_at = datetime(2026, 1, 2)
    with sqlite_session_factory.begin() as session:
        session.add_all([owner, workflow, execution, variable])

    response = app.test_client().put(f"/console/api/{scope}/{owner.id}/workflows/draft/variables/{variable.id}/reset")

    assert response.status_code == 409
    assert response.get_json() == {
        "code": "secret_variable_reset_unsupported",
        "message": (
            "This Secret variable cannot be restored to its last run value. "
            "Rerun the node that produced it to generate a new value."
        ),
        "status": 409,
    }
    with sqlite_session_factory() as session:
        reloaded = session.get(WorkflowDraftVariable, variable.id)
        assert reloaded is not None
        assert reloaded.get_value(session=session) == SecretSegment(value="temporary-debug-value")
        assert reloaded.value_type == SegmentType.SECRET
        assert reloaded.node_execution_id == execution.id
        assert reloaded.last_edited_at == variable.last_edited_at


def test_reset_routes_document_the_secret_conflict(reset_api: tuple[Flask, ExternalApi]) -> None:
    app, api = reset_api
    with app.test_request_context():
        reset_operations = [
            operation for path, operation in Swagger(api).as_dict()["paths"].items() if path.endswith("/reset")
        ]
    assert len(reset_operations) == 3
    for operation in reset_operations:
        schema = operation["put"]["responses"]["409"]["content"]["application/json"]["schema"]
        assert {"$ref": "#/components/schemas/SecretVariableResetUnsupportedError"} in schema.get("anyOf", [schema])


def test_stale_edit_preserves_secret_saved_by_concurrent_rerun(
    reset_api: tuple[Flask, ExternalApi], sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _ = reset_api
    owner = make_app(app_id=str(uuid4()), mode=AppMode.WORKFLOW)
    variable = WorkflowDraftVariable.new_node_variable(
        app_id=owner.id,
        user_id="account-1",
        node_id="aggregate",
        name="output",
        value=StringSegment(value="old output"),
        node_execution_id=str(uuid4()),
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([owner, variable])

    rerun_id = str(uuid4())
    secret = SecretSegment(value="new-credential")
    build_segment = workflow_draft_variable.build_segment_with_type

    def finish_rerun_after_edit_is_parsed(value_type: SegmentType, value: object) -> Segment:
        edit = build_segment(value_type, value)
        with sqlite_session_factory.begin() as writer:
            output = writer.get(WorkflowDraftVariable, variable.id)
            assert output is not None
            output.set_value(secret)
            output.node_execution_id = rerun_id
        return edit

    monkeypatch.setattr(workflow_draft_variable, "build_segment_with_type", finish_rerun_after_edit_is_parsed)
    response = app.test_client().patch(
        f"/console/api/apps/{owner.id}/workflows/draft/variables/{variable.id}",
        json={"name": "outdated name", "value": "outdated edit"},
    )

    assert response.status_code == 409
    assert response.get_json() == {
        "code": "conflict",
        "message": "The variable type changed while you were editing. Refresh and try again.",
        "status": 409,
    }
    with sqlite_session_factory() as session:
        saved = session.get(WorkflowDraftVariable, variable.id)
        assert saved is not None
        assert saved.get_value(session=session) == secret
        assert saved.name == "output"
        assert saved.node_execution_id == rerun_id
        assert saved.last_edited_at is None


def test_system_variable_reset_reports_its_own_reason(
    reset_api: tuple[Flask, ExternalApi], sqlite_session_factory: sessionmaker[Session]
) -> None:
    app, _ = reset_api
    owner = make_app(app_id=str(uuid4()), mode=AppMode.WORKFLOW)
    workflow = make_workflow(app_id=owner.id)
    variable = WorkflowDraftVariable.new_sys_variable(
        app_id=owner.id,
        user_id="account-1",
        name="workflow_id",
        value=StringSegment(value=workflow.id),
        node_execution_id="run",
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([owner, workflow, variable])

    response = app.test_client().put(f"/console/api/apps/{owner.id}/workflows/draft/variables/{variable.id}/reset")

    assert response.status_code == 400
    assert response.get_json() == {
        "code": "invalid_param",
        "message": f"cannot reset system variable, variable_id={variable.id}",
        "status": 400,
    }
