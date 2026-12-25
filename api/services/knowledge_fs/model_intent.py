"""Provider-qualified model identity shared by knowledge configuration and upgrades."""

from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator


class KnowledgeFSModelIntent(BaseModel):
    plugin_id: str = Field(
        min_length=1,
        max_length=255,
        validation_alias=AliasChoices("plugin_id", "pluginId"),
        serialization_alias="pluginId",
    )
    provider: str = Field(min_length=1, max_length=255)
    model: str = Field(min_length=1, max_length=255)

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class KnowledgeFSRerankIntent(BaseModel):
    enabled: bool
    model: KnowledgeFSModelIntent | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_enabled_model(self) -> KnowledgeFSRerankIntent:
        if not self.enabled or self.model is None:
            raise ValueError("Agent Knowledge Base retrieval requires an enabled rerank model")
        return self


class KnowledgeFSScoreThresholdIntent(BaseModel):
    enabled: bool
    stage: Literal["mode-final", "rerank"] = "mode-final"
    value: float | None = Field(default=None, ge=0, le=1)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_enabled_value(self) -> KnowledgeFSScoreThresholdIntent:
        if self.enabled and self.value is None:
            raise ValueError("Enabled score threshold requires a value")
        return self


class KnowledgeFSRetrievalProfileIntent(BaseModel):
    default_mode: Literal["fast", "research", "deep"] = Field(
        validation_alias=AliasChoices("default_mode", "defaultMode"),
        serialization_alias="defaultMode",
    )
    reasoning_model: KnowledgeFSModelIntent = Field(
        validation_alias=AliasChoices("reasoning_model", "reasoningModel"),
        serialization_alias="reasoningModel",
    )
    rerank: KnowledgeFSRerankIntent
    score_threshold: KnowledgeFSScoreThresholdIntent = Field(
        validation_alias=AliasChoices("score_threshold", "scoreThreshold"),
        serialization_alias="scoreThreshold",
    )
    top_k: int = Field(
        ge=1,
        le=100,
        validation_alias=AliasChoices("top_k", "topK"),
        serialization_alias="topK",
    )

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)

    @model_validator(mode="after")
    def validate_mode_threshold(self) -> KnowledgeFSRetrievalProfileIntent:
        if self.default_mode != "research" and self.score_threshold.enabled and not self.rerank.enabled:
            raise ValueError("Fast/Deep mode-final score threshold requires rerank")
        return self
