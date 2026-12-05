"""Read pipeline catalogs and manage templates shared within the admitted workspace."""

from collections.abc import Callable
from typing import Any, Protocol

from machinery.context import RequestContext
from services.entities.knowledge_entities.rag_pipeline_entities import IconInfo, PublishedTemplateContent
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.rag_pipeline.entity.workflow import PipelineScope
from services.rag_pipeline.pipeline_template.shared_dsl import ParameterTypes, shared_template_content


class PipelineTemplateCatalog(Protocol):
    def get_pipeline_templates(self, language: str, workspace_id: str) -> dict[str, Any]: ...
    def get_pipeline_template_detail(self, template_id: str, workspace_id: str) -> dict[str, Any] | None: ...


class WorkspaceTemplateStore(PipelineTemplateCatalog, Protocol):
    def update(
        self, workspace_id: str, template_id: str, *, actor_id: str, name: str, description: str, icon: IconInfo
    ) -> None: ...
    def delete(self, workspace_id: str, template_id: str) -> None: ...
    def publish(
        self, scope: PipelineScope, source: PublishedTemplateContent, *, name: str, description: str, icon: dict
    ) -> None: ...


class PipelineTemplates:
    def __init__(
        self,
        *,
        workspace: WorkspaceTemplateStore,
        public_catalog: Callable[[], PipelineTemplateCatalog],
        bundled: PipelineTemplateCatalog,
        prepare: Callable[[PipelineScope], PublishedTemplateContent],
        parameters: Callable[[str], ParameterTypes],
    ) -> None:
        self._workspace = workspace
        self._public_catalog = public_catalog
        self._bundled = bundled
        self._prepare = prepare
        self._parameters = parameters

    def list_templates(self, context: RequestContext, kind: str, language: str) -> dict[str, Any]:
        """List the workspace catalog in its requested language or use bundled English for a missing public locale."""
        workspace_id = context.active_workspace_id
        if kind != "built-in":
            return self._workspace.get_pipeline_templates(language, workspace_id)
        result = self._public_catalog().get_pipeline_templates(language, workspace_id)
        if language != "en-US" and not result.get("pipeline_templates"):
            return self._bundled.get_pipeline_templates("en-US", workspace_id)
        return result

    def detail(self, context: RequestContext, template_id: str, kind: str) -> dict[str, Any]:
        """Return the requested template and sanitize stored workspace DSL before exposing it."""
        workspace_id = context.active_workspace_id
        catalog = self._public_catalog() if kind == "built-in" else self._workspace
        detail = catalog.get_pipeline_template_detail(template_id, workspace_id)
        if detail is None:
            raise RagPipelineResourceNotFoundError("Pipeline template not found")
        if "yaml_content" in detail:
            detail["export_data"], detail["graph"] = shared_template_content(
                detail.pop("yaml_content"), self._parameters(workspace_id)
            )
        return detail

    def update(self, context: RequestContext, template_id: str, *, name: str, description: str, icon: IconInfo) -> None:
        """Replace display metadata on a template owned by the admitted workspace."""
        self._workspace.update(
            context.active_workspace_id,
            template_id,
            actor_id=context.account_id,
            name=name,
            description=description,
            icon=icon,
        )

    def delete(self, context: RequestContext, template_id: str) -> None:
        """Delete only a template owned by the admitted workspace."""
        self._workspace.delete(context.active_workspace_id, template_id)

    def publish(self, scope: PipelineScope, *, name: str, description: str, icon: dict) -> None:
        source = self._prepare(scope)
        self._workspace.publish(scope, source, name=name, description=description, icon=icon)
