from __future__ import annotations

import json
import uuid
from typing import Any, cast

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolDescription,
    ToolEntity,
    ToolIdentity,
    ToolParameter,
    ToolProviderEntity,
    ToolProviderIdentity,
    ToolProviderType,
)
from core.tools.workflow_as_tool.configuration_models import WorkflowToolFeatures, WorkflowToolGraph
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from core.tools.workflow_as_tool.tool import WorkflowTool
from models.account import Account
from models.model import App, AppMode
from models.tools import WorkflowToolProvider
from models.workflow import Workflow
from tests.helpers.unit.model_factories import make_account, make_app, make_workflow


def _controller(
    provider_id: str = "provider-1",
    *,
    session_factory: sessionmaker[Session] | None = None,
) -> WorkflowToolProviderController:
    entity = ToolProviderEntity(
        identity=ToolProviderIdentity(
            author="author",
            name="wf-provider",
            description=I18nObject(en_US="desc"),
            icon="icon.svg",
            label=I18nObject(en_US="WF"),
        ),
        credentials_schema=[],
    )
    return WorkflowToolProviderController(entity=entity, provider_id=provider_id, session_factory=session_factory)


def _app() -> App:
    return make_app(
        app_id=str(uuid.uuid4()),
        tenant_id=str(uuid.uuid4()),
        name="Workflow App",
        mode=AppMode.WORKFLOW,
        icon="workflow",
        enable_api=False,
    )


def _account() -> Account:
    return make_account(account_id=None, name="Alice", email="alice@example.com")


def _workflow(
    app: App,
    account: Account | None = None,
    *,
    graph: WorkflowToolGraph | None = None,
    features: WorkflowToolFeatures | None = None,
) -> Workflow:
    return make_workflow(
        tenant_id=app.tenant_id,
        app_id=app.id,
        version="1",
        graph=graph.model_dump() if graph is not None else {"nodes": []},
        features=features.model_dump() if features is not None else "{}",
        created_by=account.id if account else str(uuid.uuid4()),
    )


def _db_provider(
    app: App,
    account: Account,
    *,
    parameter_configuration: str = "[]",
) -> WorkflowToolProvider:
    return WorkflowToolProvider(
        name="workflow_tool",
        label="WF Provider",
        icon="icon.svg",
        app_id=app.id,
        version="1",
        user_id=account.id,
        tenant_id=app.tenant_id,
        description="desc",
        parameter_configuration=parameter_configuration,
    )


def _workflow_tool() -> WorkflowTool:
    app = _app()
    workflow = _workflow(app)
    return WorkflowTool(
        workflow_as_tool_id="provider-1",
        entity=ToolEntity(
            identity=ToolIdentity(
                author="author",
                name="workflow_tool",
                label=I18nObject(en_US="workflow_tool"),
                provider="provider-1",
            ),
            description=ToolDescription(human=I18nObject(en_US="desc"), llm="desc"),
            parameters=[],
        ),
        runtime=ToolRuntime(tenant_id=app.tenant_id),
        knowledge_retrieval=None,
        workflow_app_id=app.id,
        workflow_id=workflow.id,
        version="1",
        workflow_call_depth=0,
    )


def _persist_provider_graph(
    session: Session,
    *,
    parameter_configuration: str = "[]",
    include_app: bool = True,
    include_workflow: bool = True,
    graph: WorkflowToolGraph | None = None,
    features: WorkflowToolFeatures | None = None,
) -> tuple[WorkflowToolProvider, App, Account, Workflow]:
    account = _account()
    app = _app()
    workflow = _workflow(app, account, graph=graph, features=features)
    db_provider = _db_provider(app, account, parameter_configuration=parameter_configuration)

    session.add_all([account, db_provider])
    if include_app:
        session.add(app)
    if include_workflow:
        session.add(workflow)
    session.commit()
    return db_provider, app, account, workflow


def test_get_db_provider_tool_builds_entity(sqlite_session: Session) -> None:
    graph = WorkflowToolGraph.model_validate(
        {
            "nodes": [
                {
                    "id": "start",
                    "data": {
                        "type": "start",
                        "variables": [
                            {
                                "variable": "country",
                                "label": "Country",
                                "description": "Country",
                                "type": "select",
                                "required": True,
                                "options": ["US", "IN"],
                            }
                        ],
                    },
                },
                {
                    "id": "end",
                    "data": {
                        "type": "end",
                        "outputs": [
                            {"variable": "json", "value_type": "string", "value_selector": ["start", "json"]},
                            {"variable": "answer", "value_type": "string", "value_selector": ["start", "answer"]},
                        ],
                    },
                },
            ]
        }
    )
    features = WorkflowToolFeatures.model_validate(
        {
            "file_upload": {
                "enabled": True,
                "allowed_file_types": ["image"],
                "allowed_file_upload_methods": ["local_file"],
                "number_limits": 3,
            }
        }
    )
    db_provider, app, user, _ = _persist_provider_graph(
        sqlite_session,
        parameter_configuration=json.dumps(
            [
                {"name": "country", "description": "Country", "form": ToolParameter.ToolParameterForm.FORM.value},
                {"name": "files", "description": "files", "form": ToolParameter.ToolParameterForm.FORM.value},
            ]
        ),
        graph=graph,
        features=features,
    )
    controller = _controller(db_provider.id)

    tool = controller._get_db_provider_tool(db_provider, session=sqlite_session, user=user)

    assert tool.entity.identity.name == "workflow_tool"
    # "json" output is reserved for ToolInvokeMessage.VariableMessage and filtered out.
    properties = cast(dict[str, Any], tool.entity.output_schema["properties"])
    assert properties == {"answer": {"type": "string", "description": ""}}
    assert "json" not in properties
    assert tool.entity.parameters[0].type == ToolParameter.ToolParameterType.SELECT
    assert tool.entity.parameters[1].type == ToolParameter.ToolParameterType.SYSTEM_FILES
    assert controller.provider_type == ToolProviderType.WORKFLOW


def test_get_tool_returns_hit_or_none() -> None:
    controller = _controller()
    tool = _workflow_tool()
    controller.tools = [tool]

    assert controller.get_tool("workflow_tool") is tool
    assert controller.get_tool("missing") is None


def test_from_db_builds_controller(sqlite_session: Session) -> None:
    db_provider, app, user, workflow = _persist_provider_graph(sqlite_session)

    built = WorkflowToolProviderController.from_db(db_provider)

    assert isinstance(built, WorkflowToolProviderController)
    assert built.entity.identity.author == user.name
    assert built.provider_id == db_provider.id
    assert built.tools is not None
    assert built.tools[0].workflow_app_id == app.id
    assert built.tools[0].workflow_id == workflow.id


def test_get_tools_returns_empty_when_provider_missing(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    db_provider, _, _, _ = _persist_provider_graph(sqlite_session)
    controller = _controller(db_provider.id, session_factory=sqlite_session_factory)
    controller.tools = None

    assert controller.get_tools(str(uuid.uuid4())) == []


def test_get_tools_raises_when_app_missing(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    db_provider, _, _, _ = _persist_provider_graph(
        sqlite_session,
        include_app=False,
        include_workflow=False,
    )
    controller = _controller(db_provider.id, session_factory=sqlite_session_factory)
    controller.tools = None

    with pytest.raises(ValueError, match="app not found"):
        controller.get_tools(db_provider.tenant_id)
