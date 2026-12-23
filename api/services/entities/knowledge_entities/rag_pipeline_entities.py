from collections.abc import Mapping
from typing import Any, Literal, NamedTuple, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.rag.index_processor.index_processor_base import SummaryIndexSettingDict
from core.rag.rerank.rerank_type import RerankMode
from core.rag.retrieval.retrieval_methods import RetrievalMethod
from services.knowledge.entities.metadata import MetadataFilteringCondition
from services.knowledge.entities.retrieval_settings import KeywordSetting, VectorSetting

CURRENT_DSL_VERSION = "0.1.0"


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

    weight_type: str | None = Field(default=None, exclude_if=lambda value: value is None)
    vector_setting: VectorSetting | None
    keyword_setting: KeywordSetting | None


class IconInfo(BaseModel):
    icon: str
    icon_background: str | None = None
    icon_type: str | None = None
    icon_url: str | None = None


def default_pipeline_dataset_icon() -> IconInfo:
    return IconInfo(icon="📙", icon_background="#FFF4ED", icon_type="emoji")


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

    @classmethod
    def from_dataset(cls, settings: Mapping[str, Any], indexing_technique: str | None) -> Self:
        """Validate stored settings for a workflow node, preserving the original dataset mapping."""
        retrieval = dict(settings)
        if retrieval.get("weights") == {}:
            retrieval["weights"] = None
        if indexing_technique == IndexTechniqueType.ECONOMY:
            retrieval["search_method"] = RetrievalMethod.KEYWORD_SEARCH
        return cls.model_validate(retrieval)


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
    summary_index_setting: SummaryIndexSettingDict | None = None

    @model_validator(mode="after")
    def normalize_economy_reranker(self) -> Self:
        """A published economy configuration without a model must not enable model reranking."""
        retrieval = self.retrieval_model
        if (
            self.indexing_technique == IndexTechniqueType.ECONOMY
            and retrieval.reranking_enable is True
            and (retrieval.reranking_mode or RerankMode.RERANKING_MODEL) == RerankMode.RERANKING_MODEL
            and retrieval.reranking_model is None
        ):
            self.retrieval_model = retrieval.model_copy(update={"reranking_enable": False})
        return self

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
