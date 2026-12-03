"""Read workspace templates and publish one verified, shareable workflow snapshot."""

from collections.abc import Callable
from typing import Any, Protocol

from machinery.context import RequestContext
from services.entities.knowledge_entities.rag_pipeline_entities import PublishedTemplateContent
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.rag_pipeline.entity.workflow import PipelineScope


class StoreTemplate(Protocol):
    def __call__(
        self, scope: PipelineScope, source: PublishedTemplateContent, *, name: str, description: str, icon: dict
    ) -> None: ...


class PipelineTemplates:
    def __init__(
        self,
        read: Callable[[RequestContext, str, str], dict[str, Any] | None],
        prepare: Callable[[PipelineScope], PublishedTemplateContent],
        store: StoreTemplate,
    ) -> None:
        self._read = read
        self._prepare = prepare
        self._store = store

    def detail(self, context: RequestContext, template_id: str, kind: str) -> dict[str, Any]:
        detail = self._read(context, template_id, kind)
        if detail is None:
            raise RagPipelineResourceNotFoundError("Pipeline template not found")
        return detail

    def publish(self, scope: PipelineScope, *, name: str, description: str, icon: dict) -> None:
        source = self._prepare(scope)
        self._store(scope, source, name=name, description=description, icon=icon)
