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

    @staticmethod
    def _uuid(value: str) -> str | None:
        """Bind only canonical UUIDs to native PostgreSQL UUID columns."""
        try:
            return str(UUID(value))
        except ValueError:
            return None

    def contains_apps(self, tenant_id: str, app_ids: set[str]) -> bool:
        normalized: set[str] = set()
        for reference in app_ids:
            app_id = self._uuid(reference)
            if app_id is None:
                return False
            normalized.add(app_id)
        if not normalized:
            return True
        with self._session_factory() as session:
            return (
                set(session.scalars(select(App.id).where(App.tenant_id == tenant_id, App.id.in_(normalized))))
                == normalized
            )

    def read(self, tenant_id: str, kind: ToolProviderType, provider_id: str) -> ToolDeclarations | None:
        """Read the same operation identities as runtime in one short, read-only session."""
        if kind == ToolProviderType.MCP:
            with self._session_factory() as session:
                return self._mcp(session, tenant_id, provider_id)
        if kind not in {ToolProviderType.API, ToolProviderType.WORKFLOW}:
            return None
        provider_uuid = self._uuid(provider_id)
        if provider_uuid is None:
            return None
        with self._session_factory() as session:
            if kind == ToolProviderType.API:
                raw = session.scalar(
                    select(ApiToolProvider.tools_str).where(
                        ApiToolProvider.tenant_id == tenant_id,
                        ApiToolProvider.id == provider_uuid,
                    )
                )
                if raw is None:
                    return None
                bundles = [ApiToolBundle.model_validate(item) for item in json.loads(raw)]
                return {item.operation_id or "default_tool": item.parameters or [] for item in bundles}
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
                .where(WorkflowToolProvider.tenant_id == tenant_id, WorkflowToolProvider.id == provider_uuid)
            ).first()
            if row is None:
                return None
            provider, workflow = row
            tool = WorkflowToolProviderController.build_tool(provider, workflow, author="")
            return {provider.name: tool.entity.parameters}

    @classmethod
    def _mcp(cls, session: Session, tenant_id: str, reference: str) -> ToolDeclarations | None:
        stmt = select(MCPToolProvider.tools).where(MCPToolProvider.tenant_id == tenant_id)
        provider_uuid = cls._uuid(reference)
        tools = session.scalar(stmt.where(MCPToolProvider.id == provider_uuid)) if provider_uuid else None
        if tools is None:
            tools = session.scalar(stmt.where(MCPToolProvider.server_identifier == reference))
        if tools is None:
            return None
        return {
            declaration[0].name: declaration[1]
            for item in json.loads(tools)
            if (declaration := MCPToolProviderController.compatible_declaration(item)) is not None
        }
