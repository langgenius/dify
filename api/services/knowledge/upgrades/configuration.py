"""Build the target retrieval profile from validated upgrade choices."""

from __future__ import annotations

from models.provider_ids import ModelProviderID
from services.knowledge.upgrades.contracts import (
    KnowledgeFSUpgradeResolvedModels,
    ResolvedConfiguration,
    UpgradeConfigSnapshot,
)
from services.knowledge_fs.model_intent import (
    KnowledgeFSModelIntent,
    KnowledgeFSRerankIntent,
    KnowledgeFSRetrievalProfileIntent,
    KnowledgeFSScoreThresholdIntent,
)


def build_resolved_configuration(
    config_snapshot: UpgradeConfigSnapshot, models: KnowledgeFSUpgradeResolvedModels
) -> ResolvedConfiguration:
    """Build a new-space profile from validated models without changing the click-time snapshot."""
    retrieval = config_snapshot.get("retrieval_model") or {}
    threshold_enabled = bool(retrieval.get("score_threshold_enabled"))
    threshold_value = retrieval.get("score_threshold")
    profile = KnowledgeFSRetrievalProfileIntent(
        default_mode="fast",
        reasoning_model=models.reasoning,
        rerank=KnowledgeFSRerankIntent(enabled=True, model=models.rerank),
        score_threshold=KnowledgeFSScoreThresholdIntent(
            enabled=threshold_enabled,
            stage="mode-final",
            value=float(threshold_value) if threshold_enabled and threshold_value is not None else None,
        ),
        top_k=max(1, min(100, int(retrieval.get("top_k") or 4))),
    )
    return ResolvedConfiguration(embedding=models.embedding, retrieval=profile)


def model_intent(provider: str, model: str) -> KnowledgeFSModelIntent:
    provider_id = ModelProviderID(provider)
    return KnowledgeFSModelIntent(plugin_id=provider_id.plugin_id, provider=provider_id.provider_name, model=model)
