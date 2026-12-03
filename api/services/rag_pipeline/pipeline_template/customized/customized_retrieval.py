from typing import Any, TypedDict, override

from sqlalchemy import select
from sqlalchemy.orm import Session

from libs.login import resolve_tenant_id_fallback
from models.dataset import PipelineCustomizedTemplate
from repositories.knowledge.pipeline_query_repository import read_customized_template
from services.rag_pipeline.pipeline_template.pipeline_template_base import PipelineTemplateRetrievalBase
from services.rag_pipeline.pipeline_template.pipeline_template_type import PipelineTemplateType


class CustomizedTemplateItemDict(TypedDict):
    id: str
    name: str
    description: str
    icon: dict[str, Any]
    position: int
    chunk_structure: str


class CustomizedTemplatesResultDict(TypedDict):
    pipeline_templates: list[CustomizedTemplateItemDict]


class CustomizedPipelineTemplateRetrieval(PipelineTemplateRetrievalBase):
    """
    Retrieval recommended app from database
    """

    @override
    def get_pipeline_templates(
        self, language: str, current_tenant_id: str | None = None, *, session: Session
    ) -> dict[str, Any]:
        current_tenant_id = resolve_tenant_id_fallback(current_tenant_id)
        return self.fetch_pipeline_templates_from_customized(
            tenant_id=current_tenant_id, language=language, session=session
        )

    @override
    def get_pipeline_template_detail(
        self, template_id: str, current_tenant_id: str, *, session: Session
    ) -> dict[str, Any] | None:
        return read_customized_template(session, current_tenant_id, template_id)

    @override
    def get_type(self) -> str:
        return PipelineTemplateType.CUSTOMIZED

    @classmethod
    def fetch_pipeline_templates_from_customized(
        cls, tenant_id: str, language: str, *, session: Session
    ) -> dict[str, Any]:
        """
        Fetch pipeline templates from db.
        :param tenant_id: tenant id
        :param language: language
        :return:
        """
        pipeline_customized_templates = session.scalars(
            select(PipelineCustomizedTemplate)
            .where(
                PipelineCustomizedTemplate.tenant_id == tenant_id,
                PipelineCustomizedTemplate.language == language,
            )
            .order_by(PipelineCustomizedTemplate.position.asc(), PipelineCustomizedTemplate.created_at.desc())
        ).all()
        recommended_pipelines_results: list[CustomizedTemplateItemDict] = []
        for pipeline_customized_template in pipeline_customized_templates:
            recommended_pipeline_result: CustomizedTemplateItemDict = {
                "id": pipeline_customized_template.id,
                "name": pipeline_customized_template.name,
                "description": pipeline_customized_template.description,
                "icon": pipeline_customized_template.icon,
                "position": pipeline_customized_template.position,
                "chunk_structure": pipeline_customized_template.chunk_structure,
            }
            recommended_pipelines_results.append(recommended_pipeline_result)

        return {"pipeline_templates": recommended_pipelines_results}
