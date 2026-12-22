"""Exporting pipelines as DSL documents and checking the dependencies of imported ones."""

from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any

import yaml

from domain.rag_pipeline.dsl import build_export_document
from machinery.context import RequestContext
from services.dsl_dataset_reference import export_dataset_reference
from services.rag_pipeline.dsl.contracts import PipelineDependencies, PipelineDslRepository, PipelineExportSource
from services.rag_pipeline.dsl.errors import PipelineNotFoundError


class PipelineDslExportService:
    """Exports pipelines of the caller's workspace."""

    def __init__(
        self,
        *,
        pipelines: PipelineDslRepository,
        dependencies: PipelineDependencies,
        redact: Callable[[str, Mapping[str, Any]], None],
    ) -> None:
        self._redact = redact
        self._pipelines = pipelines
        self._dependencies = dependencies

    def export(
        self, context: RequestContext, pipeline_id: str, *, include_secret: bool, dataset_id: str | None = None
    ) -> str:
        """Return the pipeline's draft as a YAML document.

        Secret variables and credential references are left out unless ``include_secret`` is set.
        Knowledge base ids are always replaced with references only this workspace can restore. No
        database transaction is open while plugin dependencies are derived.

        Raises ``PipelineNotFoundError`` when the workspace has no such pipeline, and
        ``PipelineExportError`` when it has no knowledge base, no draft workflow, or uses a plugin that
        cannot be declared.
        """
        workspace_id = context.active_workspace_id
        source = self._pipelines.read_export_source(
            workspace_id, pipeline_id, include_secret=include_secret, dataset_id=dataset_id
        )
        return self.render(workspace_id, source, include_secret=include_secret)

    def render(self, workspace_id: str, source: PipelineExportSource, *, include_secret: bool) -> str:
        """Render a scoped workflow snapshot, redacting shared values after dependency discovery."""
        document = build_export_document(
            name=source.name,
            description=source.description,
            icon=source.icon,
            workflow=source.workflow,
            dependencies=self._dependencies.for_export(workspace_id, source.dependency_source),
            include_secret=include_secret,
            export_reference=partial(_export_reference, workspace_id),
        )
        if not include_secret:
            self._redact(workspace_id, document["workflow"])
        return yaml.safe_dump(document, allow_unicode=True)

    def check_dependencies(
        self, context: RequestContext, pipeline_id: str, *, dataset_id: str | None = None
    ) -> Sequence[Mapping[str, object]]:
        """Return the plugins an imported pipeline declared that the workspace has not installed.

        A pipeline with no remembered declaration has none missing. Raises ``PipelineNotFoundError`` when
        the workspace has no such pipeline, and ``PipelineDslDependencyError`` when the remembered
        declaration cannot be read.
        """
        workspace_id = context.active_workspace_id
        if not self._pipelines.pipeline_exists(workspace_id, pipeline_id, dataset_id=dataset_id):
            raise PipelineNotFoundError("Pipeline not found")
        return self._dependencies.missing(workspace_id, pipeline_id)


def _export_reference(workspace_id: str, dataset_id: str) -> str:
    return export_dataset_reference(dataset_id=dataset_id, workspace_id=workspace_id)
