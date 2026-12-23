"""Tenant-scoped tool declarations. No credential reads, MCP connections or tool invocations."""

import json
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.tools.entities.tool_bundle import ApiToolBundle
from core.tools.entities.tool_entities import ToolProviderType
from core.tools.mcp_tool.provider import MCPToolProviderController
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from models.model import App
from models.tools import ApiToolProvider, MCPToolProvider, WorkflowToolProvider
from models.workflow import Workflow
from services.agent.tool_validation import ToolDeclarations


class AgentToolCatalogRepository:
    def __init__(self, session_factory: Callable[[], Session]) -> None:
        self._session_factory = session_factory

    def contains_apps(self, tenant_id: str, app_ids: set[str]) -> bool:
        with self._session_factory() as session:
            return (
                set(session.scalars(select(App.id).where(App.tenant_id == tenant_id, App.id.in_(app_ids)))) == app_ids
            )

    def read(self, tenant_id: str, kind: ToolProviderType, provider_id: str) -> ToolDeclarations | None:
        """Read the same operation identities as runtime in one short, read-only session."""
        with self._session_factory() as session:
            if kind == ToolProviderType.MCP:
                return self._mcp(session, tenant_id, provider_id)
            if kind == ToolProviderType.API:
                raw = session.scalar(
                    select(ApiToolProvider.tools_str).where(
                        ApiToolProvider.tenant_id == tenant_id,
                        ApiToolProvider.id == provider_id,
                    )
                )
                if raw is None:
                    return None
                bundles = [ApiToolBundle.model_validate(item) for item in json.loads(raw)]
                return {item.operation_id or "default_tool": item.parameters or [] for item in bundles}
            if kind == ToolProviderType.WORKFLOW:
                row = session.execute(
                    select(WorkflowToolProvider, Workflow)
                    .join(
                        Workflow,
                        (
                            (Workflow.app_id == WorkflowToolProvider.app_id)
                            & (Workflow.version == WorkflowToolProvider.version)
                            & (Workflow.tenant_id == WorkflowToolProvider.tenant_id)
                        ),
                    )
                    .where(WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.id == provider_id)
                ).first()
                if row is None:
                    return None
                provider, workflow = row
                tool = WorkflowToolProviderController.build_tool(provider, workflow, author="")
                return {provider.name: tool.entity.parameters}
        return None

    @staticmethod
    def _mcp(session: Session, tenant_id: str, reference: str) -> ToolDeclarations | None:
        stmt = select(MCPToolProvider.tools).where(MCPToolProvider.tenant_id == tenant_id)
        try:
            UUID(reference)
        except ValueError:
            tools = None
        else:
            tools = session.scalar(stmt.where(MCPToolProvider.id == reference))
        if tools is None:
            tools = session.scalar(stmt.where(MCPToolProvider.server_identifier == reference))
        if tools is None:
            return None
        return {
            declaration[0].name: declaration[1]
            for item in json.loads(tools)
            if (declaration := MCPToolProviderController.compatible_declaration(item)) is not None
        }
