from typing import TypedDict

from pydantic import BaseModel, ConfigDict, Field


class RerankingModelConfig(BaseModel):
    """
    Canonical reranking model configuration.

    Accepts both naming conventions:
    - reranking_provider_name / reranking_model_name (services layer)
    - provider / model (workflow layer via validation_alias)
    """

    model_config = ConfigDict(populate_by_name=True)

    reranking_provider_name: str = Field(validation_alias="provider")
    reranking_model_name: str = Field(validation_alias="model")

    @property
    def provider(self) -> str:
        return self.reranking_provider_name

    @property
    def model(self) -> str:
        return self.reranking_model_name


class VectorSetting(BaseModel):
    """
    Vector Setting.
    """

    vector_weight: float
    embedding_provider_name: str
    embedding_model_name: str


class KeywordSetting(BaseModel):
    """
    Keyword Setting.
    """

    keyword_weight: float


class WeightedScoreConfig(BaseModel):
    """
    Weighted score Config.
    """

    vector_setting: VectorSetting
    keyword_setting: KeywordSetting


class RerankingModelDict(TypedDict):
    reranking_provider_name: str
    reranking_model_name: str


class VectorSettingDict(TypedDict):
    vector_weight: float
    embedding_provider_name: str
    embedding_model_name: str


class KeywordSettingDict(TypedDict):
    keyword_weight: float


class WeightsDict(TypedDict):
    vector_setting: VectorSettingDict
    keyword_setting: KeywordSettingDict


def resolve_saved_hybrid_weights(
    weights: object, *, embedding_model_provider: str | None, embedding_model: str | None
) -> dict[str, object] | None:
    """Prepare raw Hybrid Search weights saved with the rerank-model flag off.

    Callers supply the dataset's own embedding settings when available. Return None for weights without
    both setting dictionaries. Fill empty embedding strings on a copy and leave field validation to the caller.
    """
    if not isinstance(weights, dict):
        return None
    vector_setting = weights.get("vector_setting")
    if not isinstance(vector_setting, dict) or not isinstance(weights.get("keyword_setting"), dict):
        return None

    vector_setting = dict(vector_setting)
    if vector_setting.get("embedding_provider_name") == "" and embedding_model_provider:
        vector_setting["embedding_provider_name"] = embedding_model_provider
    if vector_setting.get("embedding_model_name") == "" and embedding_model:
        vector_setting["embedding_model_name"] = embedding_model
    return {**weights, "vector_setting": vector_setting}
