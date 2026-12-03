"""Resolve a workspace template or publish the admitted pipeline snapshot."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from core.plugin.entities.plugin_daemon import (
    PluginAgentProviderEntity,
    PluginDaemonInnerError,
    PluginDatasourceProviderEntity,
    PluginToolProviderEntity,
)
from core.plugin.impl.exc import PluginDaemonError
from machinery.context import RequestContext
from repositories.knowledge.pipeline_query_repository import read_pipeline_export
from services.entities.knowledge_entities.rag_pipeline_entities import PublishedTemplateContent
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.rag_pipeline.entity.workflow import PipelineScope
from services.rag_pipeline.pipeline_template.shared_dsl import ParameterTypes, shared_template_content
from services.rag_pipeline.rag_pipeline import RagPipelineService
from services.rag_pipeline.rag_pipeline_dsl_service import RagPipelineDslService


@dataclass(frozen=True)
class PluginParameterDeclarations:
    datasource: Callable[[str, str], PluginDatasourceProviderEntity]
    tool: Callable[[str, str], PluginToolProviderEntity]
    agent: Callable[[str, str], PluginAgentProviderEntity]

    def for_workspace(self, tenant_id: str) -> ParameterTypes:
        @cache
        def declarations(kind: str, provider: str) -> tuple[str, dict[str, dict[str, str]]]:
            try:
                if kind == "datasource":
                    source = self.datasource(tenant_id, provider)
                    version, items = source.plugin_unique_identifier, source.declaration.datasources
                elif kind == "agent":
                    strategy = self.agent(tenant_id, provider)
                    version, items = strategy.plugin_unique_identifier, strategy.declaration.strategies
                else:
                    tools = self.tool(tenant_id, provider)
                    version, items = tools.plugin_unique_identifier, tools.declaration.tools
                return version, {item.identity.name: {p.name: p.type for p in item.parameters} for item in items}
            except (PluginDaemonError, PluginDaemonInnerError, ValueError):
                # Missing plugins and unavailable declarations require users to rebind unknown literals.
                return "", {}

        def resolve(kind: str, provider: str, name: str, version: str) -> Mapping[str, str]:
            installed_version, types = declarations(kind, provider)
            return types.get(name, {}) if not version or version == installed_version else {}

        return resolve


def read_template(
    context: RequestContext,
    template_id: str,
    kind: str,
    *,
    sessions: sessionmaker[Session],
    parameters: PluginParameterDeclarations,
) -> dict[str, Any] | None:
    with sessions() as session:
        detail = RagPipelineService.get_pipeline_template_detail(
            template_id, context.active_workspace_id, type=kind, session=session
        )
    if detail is not None and "yaml_content" in detail:
        detail["export_data"], detail["graph"] = shared_template_content(
            detail.pop("yaml_content"), parameters.for_workspace(context.active_workspace_id)
        )
    return detail


def prepare_template(
    scope: PipelineScope, *, sessions: sessionmaker[Session], parameters: PluginParameterDeclarations
) -> PublishedTemplateContent:
    """Release the read transaction before detecting plugin dependencies for the snapshot."""
    dataset, workflow, description = read_pipeline_export(scope, published=True, sessions=sessions)
    if not dataset.chunk_structure:
        raise RagPipelineResourceNotFoundError("Published knowledge index configuration not found")
    content = RagPipelineDslService.export_workflow(
        dataset,
        workflow,
        description=description,
        include_secret=False,
        resolve=parameters.for_workspace(dataset.tenant_id),
    )
    return PublishedTemplateContent(workflow.id, dataset.chunk_structure, content)
