from typing import Literal, NamedTuple

from pydantic import BaseModel, Field, field_validator

from core.rag.retrieval.retrieval_methods import RetrievalMethod
from enums.dsl import ImportStatus
from services.knowledge.entities.metadata import MetadataFilteringCondition
from services.knowledge.entities.retrieval_settings import KeywordSetting, VectorSetting

CURRENT_DSL_VERSION = "0.1.0"


class RagPipelineImportInfo(BaseModel):
    id: str
    status: ImportStatus
    pipeline_id: str | None = None
    current_dsl_version: str = CURRENT_DSL_VERSION
    imported_dsl_version: str = ""
    error: str = ""
    dataset_id: str | None = None
    # Internal creation outcome for post-commit authorization; never part of the DSL response.
    dataset_created: bool = Field(default=False, exclude=True)
    private_template: bool = Field(default=False, exclude=True)


class RerankingModelConfig(BaseModel):
    """
    Reranking Model Config.
    """

    reranking_provider_name: str | None = ""
    reranking_model_name: str | None = ""


class WeightedScoreConfig(BaseModel):
    """
    Weighted score Config.
    """

    vector_setting: VectorSetting | None
    keyword_setting: KeywordSetting | None


class IconInfo(BaseModel):
    icon: str
    icon_background: str | None = None
    icon_type: str | None = None
    icon_url: str | None = None


def default_pipeline_dataset_icon() -> IconInfo:
    return IconInfo(icon="📙", icon_background="#FFF4ED", icon_type="emoji")


class PipelineTemplateInfoEntity(BaseModel):
    name: str
    description: str
    icon_info: IconInfo


class RetrievalSetting(BaseModel):
    """
    Retrieval Setting.
    """

    search_method: RetrievalMethod
    top_k: int
    score_threshold: float | None = 0.5
    score_threshold_enabled: bool = False
    reranking_mode: str | None = "reranking_model"
    reranking_enable: bool | None = True
    reranking_model: RerankingModelConfig | None = None
    weights: WeightedScoreConfig | None = None
    metadata_filtering_conditions: MetadataFilteringCondition | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class KnowledgeConfiguration(BaseModel):
    """
    Knowledge Base Configuration.
    """

    chunk_structure: str
    indexing_technique: Literal["high_quality", "economy"]
    embedding_model_provider: str = ""
    embedding_model: str = ""
    keyword_number: int | None = 10
    retrieval_model: RetrievalSetting
    # add summary index setting
    summary_index_setting: dict[str, object] | None = None

    @field_validator("embedding_model_provider", "embedding_model", mode="before")
    @classmethod
    def validate_embedding_model_fields(cls, v: str | None) -> str:
        if v is None:
            return ""
        return v


class PublishedTemplateContent(NamedTuple):
    version_id: str
    chunk_structure: str
    yaml_content: str
