import json
import logging
from datetime import datetime
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import sessionmaker

from core.tools.__base.tool_provider import ToolProviderController
from core.tools.entities.api_entities import ToolApiEntity, ToolProviderApiEntity
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolProviderEntity,
    ToolProviderIdentity,
    WorkflowToolParameterConfiguration,
    emoji_icon_adapter,
)
from core.tools.tool_label_manager import ToolLabelManager
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from core.tools.workflow_as_tool.tool import WorkflowTool
from enums import AppStatus
from extensions.ext_database import db
from graphon.model_runtime.utils.encoders import jsonable_encoder
from models.model import App
from models.tools import WorkflowToolProvider
from models.workflow import Workflow
from repositories.app.console_visibility import find_console_app
from services.tools.tools_transform_service import ToolTransformService
from services.workflow.tool_credentials import WorkflowToolEndUserAuthError, first_end_user_tool_node

logger = logging.getLogger(__name__)


def _validate_workflow_tool(provider: WorkflowToolProvider, workflow: Workflow) -> WorkflowToolProviderController:
    """Validate the loaded graph without opening another Session while holding the App lock."""
    controller = WorkflowToolProviderController(
        entity=ToolProviderEntity(
            identity=ToolProviderIdentity(
                author="",
                name=provider.label,
                label=I18nObject(en_US=provider.label, zh_Hans=provider.label),
                description=I18nObject(en_US=provider.description, zh_Hans=provider.description),
                icon=provider.icon,
            ),
            credentials_schema=[],
            plugin_id=None,
        ),
        provider_id=provider.id,
    )
    # This controller is only used for validation and labels, which do not consume the author.
    controller.tools = [WorkflowToolProviderController.build_tool(provider, workflow, author="")]
    return controller


class WorkflowToolManageService:
    """
    Service class for managing workflow tools.
    """

    @staticmethod
    def create_workflow_tool(
        *,
        user_id: str,
        tenant_id: str,
        workflow_app_id: str,
        name: str,
        label: str,
        icon: dict[str, Any],
        description: str,
        parameters: list[WorkflowToolParameterConfiguration],
        privacy_policy: str = "",
        labels: list[str] | None = None,
        import_id: str = "",
    ):
        # check if the name is unique
        existing_workflow_tool_provider: WorkflowToolProvider | None = None
        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            # query if the name or app_id exists
            existing_workflow_tool_provider = _session.scalar(
                select(WorkflowToolProvider)
                .where(
                    WorkflowToolProvider.tenant_id == tenant_id,
                    # name or app_id
                    or_(WorkflowToolProvider.name == name, WorkflowToolProvider.app_id == workflow_app_id),
                )
                .limit(1)
            )

        # if the name or app_id exists raise error
        if existing_workflow_tool_provider is not None:
            raise ValueError(f"Tool with name {name} or app_id {workflow_app_id} already exists")

        # Serialize conversion with publication, which locks the same App row.
        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            app = find_console_app(_session, workspace_id=tenant_id, app_id=workflow_app_id, for_update=True)
            if app is None:
                raise ValueError(f"App {workflow_app_id} not found")
            workflow = app.workflow_with_session(session=_session)
            if workflow is None:
                raise ValueError(f"Workflow not found for app {workflow_app_id}")
            if node_id := first_end_user_tool_node(workflow.graph_dict):
                raise WorkflowToolEndUserAuthError(node_id)

            workflow_tool_provider = WorkflowToolProvider(
                tenant_id=tenant_id,
                user_id=user_id,
                app_id=workflow_app_id,
                name=name,
                label=label,
                icon=json.dumps(icon),
                description=description,
                parameter_configuration=json.dumps([p.model_dump() for p in parameters]),
                privacy_policy=privacy_policy,
                version=workflow.version,
            )
            if import_id:
                workflow_tool_provider.id = import_id
            try:
                controller = _validate_workflow_tool(workflow_tool_provider, workflow)
            except Exception as e:
                logger.warning(e, exc_info=True)
                raise ValueError(str(e)) from e
            _session.add(workflow_tool_provider)

        if labels is not None:
            ToolLabelManager.update_tool_labels(controller, labels)

        return {"result": "success"}

    @classmethod
    def update_workflow_tool(
        cls,
        user_id: str,
        tenant_id: str,
        workflow_tool_id: str,
        name: str,
        label: str,
        icon: dict[str, Any],
        description: str,
        parameters: list[WorkflowToolParameterConfiguration],
        privacy_policy: str = "",
        labels: list[str] | None = None,
    ):
        """
        Update a workflow tool.

        :param user_id: the user id
        :param tenant_id: the tenant id
        :param workflow_tool_id: workflow tool id
        :param name: name
        :param label: label
        :param icon: icon
        :param description: description
        :param parameters: parameters
        :param privacy_policy: privacy policy
        :param labels: labels
        :return: the updated tool
        """

        existing_workflow_tool_provider: WorkflowToolProvider | None = None
        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            # query if the name exists for other tools
            existing_workflow_tool_provider = _session.scalar(
                select(WorkflowToolProvider)
                .where(
                    WorkflowToolProvider.tenant_id == tenant_id,
                    WorkflowToolProvider.name == name,
                    WorkflowToolProvider.id != workflow_tool_id,
                )
                .limit(1)
            )

        # if the name exists raise error
        if existing_workflow_tool_provider is not None:
            raise ValueError(f"Tool with name {name} already exists")

        # query the workflow tool provider
        workflow_tool_provider: WorkflowToolProvider | None = None
        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            workflow_tool_provider = _session.scalar(
                select(WorkflowToolProvider)
                .where(WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.id == workflow_tool_id)
                .limit(1)
            )

        # if not found raise error
        if workflow_tool_provider is None:
            raise ValueError(f"Tool {workflow_tool_id} not found")

        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            app = find_console_app(
                _session, workspace_id=tenant_id, app_id=workflow_tool_provider.app_id, for_update=True
            )
            if app is None:
                raise ValueError(f"App {workflow_tool_provider.app_id} not found")
            workflow = app.workflow_with_session(session=_session)
            if workflow is None:
                raise ValueError(f"Workflow not found for app {workflow_tool_provider.app_id}")
            if node_id := first_end_user_tool_node(workflow.graph_dict):
                raise WorkflowToolEndUserAuthError(node_id)

            _session.add(workflow_tool_provider)

            # update workflow tool provider
            workflow_tool_provider.name = name
            workflow_tool_provider.label = label
            workflow_tool_provider.icon = json.dumps(icon)
            workflow_tool_provider.description = description
            workflow_tool_provider.parameter_configuration = json.dumps([p.model_dump() for p in parameters])
            workflow_tool_provider.privacy_policy = privacy_policy
            workflow_tool_provider.version = workflow.version
            workflow_tool_provider.updated_at = datetime.now()

            try:
                controller = _validate_workflow_tool(workflow_tool_provider, workflow)
            except Exception as e:
                raise ValueError(str(e)) from e

            if labels is not None:
                ToolLabelManager.update_tool_labels(
                    controller,
                    labels,
                    session=_session,
                )

        return {"result": "success"}

    @classmethod
    def list_tenant_workflow_tools(cls, user_id: str, tenant_id: str) -> list[ToolProviderApiEntity]:
        """
        List workflow tools.

        :param user_id: the user id
        :param tenant_id: the tenant id
        :return: the list of tools
        """

        providers: list[WorkflowToolProvider] = []
        app_status_by_id: dict[str, AppStatus] = {}
        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            providers = list(
                _session.scalars(select(WorkflowToolProvider).where(WorkflowToolProvider.tenant_id == tenant_id)).all()
            )
            app_ids = {provider.app_id for provider in providers if provider.app_id}
            if app_ids:
                app_status_by_id = dict(
                    _session.execute(
                        select(App.id, App.status).where(
                            App.tenant_id == tenant_id,
                            App.id.in_(app_ids),
                        )
                    )
                    .tuples()
                    .all()
                )

        # Create a mapping from provider_id to app_id
        provider_id_to_app_id = {provider.id: provider.app_id for provider in providers}

        tools: list[WorkflowToolProviderController] = []
        for provider in providers:
            try:
                tools.append(ToolTransformService.workflow_provider_to_controller(provider))
            except Exception:
                # skip deleted tools
                logger.exception("Failed to load workflow tool provider %s", provider.id)

        labels = ToolLabelManager.get_tools_labels([tool for tool in tools if isinstance(tool, ToolProviderController)])

        result: list[ToolProviderApiEntity] = []

        for tool in tools:
            workflow_app_id = provider_id_to_app_id.get(tool.provider_id)
            user_tool_provider = ToolTransformService.workflow_provider_to_user_provider(
                provider_controller=tool,
                labels=labels.get(tool.provider_id, []),
                workflow_app_id=workflow_app_id,
                workflow_app_status=app_status_by_id.get(workflow_app_id) if workflow_app_id else None,
            )
            ToolTransformService.repack_provider(tenant_id=tenant_id, provider=user_tool_provider)
            user_tool_provider.tools = [
                ToolTransformService.convert_tool_entity_to_api_entity(
                    tool=tool.get_tools(tenant_id)[0],
                    labels=labels.get(tool.provider_id, []),
                    tenant_id=tenant_id,
                )
            ]
            result.append(user_tool_provider)

        return result

    @classmethod
    def delete_workflow_tool(cls, user_id: str, tenant_id: str, workflow_tool_id: str):
        """
        Delete a workflow tool.

        :param user_id: the user id
        :param tenant_id: the tenant id
        :param workflow_tool_id: the workflow tool id
        """

        with sessionmaker(db.engine).begin() as _session:
            provider_app_id = _session.scalar(
                select(WorkflowToolProvider.app_id)
                .where(WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.id == workflow_tool_id)
                .limit(1)
            )
            if provider_app_id is not None:
                find_console_app(_session, workspace_id=tenant_id, app_id=provider_app_id, for_update=True)
            _ = _session.execute(
                delete(WorkflowToolProvider).where(
                    WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.id == workflow_tool_id
                )
            )

        return {"result": "success"}

    @classmethod
    def get_workflow_tool_by_tool_id(cls, user_id: str, tenant_id: str, workflow_tool_id: str):
        """
        Get a workflow tool.

        :param user_id: the user id
        :param tenant_id: the tenant id
        :param workflow_tool_id: the workflow tool id
        :return: the tool
        """

        tool_provider: WorkflowToolProvider | None = None
        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            tool_provider = _session.scalar(
                select(WorkflowToolProvider)
                .where(WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.id == workflow_tool_id)
                .limit(1)
            )

        return cls._get_workflow_tool(tenant_id, tool_provider)

    @classmethod
    def get_workflow_tool_by_app_id(cls, user_id: str, tenant_id: str, workflow_app_id: str):
        """
        Get a workflow tool.

        :param user_id: the user id
        :param tenant_id: the tenant id
        :param workflow_app_id: the workflow app id
        :return: the tool
        """

        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            tool_provider: WorkflowToolProvider | None = _session.scalar(
                select(WorkflowToolProvider)
                .where(WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.app_id == workflow_app_id)
                .limit(1)
            )

        return cls._get_workflow_tool(tenant_id, tool_provider)

    @classmethod
    def _get_workflow_tool(cls, tenant_id: str, db_tool: WorkflowToolProvider | None):
        """
        Get a workflow tool.

        :db_tool: the database tool
        :return: the tool
        """
        if db_tool is None:
            raise ValueError("Tool not found")

        workflow_app: App | None = None
        workflow: Workflow | None = None
        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            workflow_app = _session.scalar(
                select(App).where(App.id == db_tool.app_id, App.tenant_id == db_tool.tenant_id).limit(1)
            )
            if workflow_app is not None:
                workflow = workflow_app.workflow_with_session(session=_session)

        if workflow_app is None:
            raise ValueError(f"App {db_tool.app_id} not found")

        if not workflow:
            raise ValueError("Workflow not found")

        tool = ToolTransformService.workflow_provider_to_controller(db_tool)
        workflow_tools: list[WorkflowTool] = tool.get_tools(tenant_id)
        if len(workflow_tools) == 0:
            raise ValueError(f"Tool {db_tool.id} not found")

        tool_entity = workflow_tools[0].entity
        # get output schema from workflow tool entity
        output_schema = tool_entity.output_schema

        return {
            "name": db_tool.name,
            "label": db_tool.label,
            "workflow_tool_id": db_tool.id,
            "workflow_app_id": db_tool.app_id,
            "workflow_app_status": workflow_app.status,
            "icon": emoji_icon_adapter.validate_json(db_tool.icon),
            "description": db_tool.description,
            "parameters": jsonable_encoder(db_tool.parameter_configurations),
            "output_schema": output_schema,
            "tool": ToolTransformService.convert_tool_entity_to_api_entity(
                tool=tool.get_tools(db_tool.tenant_id)[0],
                labels=ToolLabelManager.get_tool_labels(tool),
                tenant_id=tenant_id,
            ),
            "synced": workflow.version == db_tool.version,
            "privacy_policy": db_tool.privacy_policy,
        }

    @classmethod
    def list_single_workflow_tools(cls, user_id: str, tenant_id: str, workflow_tool_id: str) -> list[ToolApiEntity]:
        """
        List workflow tool provider tools.

        :param user_id: the user id
        :param tenant_id: the tenant id
        :param workflow_tool_id: the workflow tool id
        :return: the list of tools
        """

        provider: WorkflowToolProvider | None = None
        with sessionmaker(db.engine, expire_on_commit=False).begin() as _session:
            provider = _session.scalar(
                select(WorkflowToolProvider)
                .where(WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.id == workflow_tool_id)
                .limit(1)
            )

        if provider is None:
            raise ValueError(f"Tool {workflow_tool_id} not found")

        tool = ToolTransformService.workflow_provider_to_controller(provider)
        workflow_tools: list[WorkflowTool] = tool.get_tools(tenant_id)
        if len(workflow_tools) == 0:
            raise ValueError(f"Tool {workflow_tool_id} not found")

        return [
            ToolTransformService.convert_tool_entity_to_api_entity(
                tool=tool.get_tools(provider.tenant_id)[0],
                labels=ToolLabelManager.get_tool_labels(tool),
                tenant_id=tenant_id,
            )
        ]
