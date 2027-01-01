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
from repositories.knowledge.pipeline_query_repository import read_pipeline_export
from repositories.knowledge.rag_pipeline_repository import pipeline_export_source
from services.entities.knowledge_entities.rag_pipeline_entities import PublishedTemplateContent
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.rag_pipeline.dsl.exporting import PipelineDslExportService
from services.rag_pipeline.entity.workflow import PipelineScope
from services.rag_pipeline.pipeline_template.shared_dsl import ParameterTypes, remove_workflow_credentials


@dataclass(frozen=True)
class PluginParameterDeclarations:
    datasource: Callable[[str, str], PluginDatasourceProviderEntity]
    tool: Callable[[str, str], PluginToolProviderEntity]
    agent: Callable[[str, str], PluginAgentProviderEntity]

    def redact(self, tenant_id: str, workflow: Mapping[str, Any]) -> None:
        remove_workflow_credentials(workflow, self.for_workspace(tenant_id))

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


def prepare_template(
    scope: PipelineScope, *, sessions: sessionmaker[Session], exporting: PipelineDslExportService
) -> PublishedTemplateContent:
    """Release the read transaction before detecting plugin dependencies for the snapshot."""
    inputs = read_pipeline_export(scope, published=True, sessions=sessions)
    dataset = inputs.dataset
    if not dataset.chunk_structure:
        raise RagPipelineResourceNotFoundError("Published knowledge index configuration not found")
    source = pipeline_export_source(
        dataset,
        inputs.workflow,
        description=inputs.description,
        include_secret=False,
        icon_upload=inputs.icon_upload,
    )
    content = exporting.render(dataset.tenant_id, source, include_secret=False)
    return PublishedTemplateContent(inputs.workflow.id, dataset.chunk_structure, content)
