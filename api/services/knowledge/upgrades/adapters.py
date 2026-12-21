"""Model-provider and queue adapters for Classic knowledge upgrades."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import uuid4

from core.entities.model_entities import ModelStatus, ModelWithProviderEntity
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from graphon.model_runtime.entities.model_entities import ModelType
from models.provider_ids import ModelProviderID
from services.knowledge.upgrades.configuration import build_resolved_configuration, model_intent
from services.knowledge.upgrades.contracts import (
    KnowledgeFSUpgradeModelChoice,
    KnowledgeFSUpgradeModelIssueResponse,
    KnowledgeFSUpgradeModelPreferences,
    KnowledgeFSUpgradeModelRecommendationResponse,
    KnowledgeFSUpgradeModelRecommendationsResponse,
    KnowledgeFSUpgradeModelsPayload,
    KnowledgeFSUpgradeModelUnavailableReason,
    KnowledgeFSUpgradeResolvedModels,
    UpgradeClaims,
)
from services.knowledge.upgrades.errors import (
    KnowledgeFSUpgradeError,
    KnowledgeFSUpgradeModelsUnavailableError,
)
from services.knowledge_fs.model_intent import KnowledgeFSModelIntent


class KnowledgeFSUpgradeModelResolver:
    """Use the same workspace model statuses for suggestions and start admission."""

    def __init__(self, *, tenant_id: str) -> None:
        provider_manager = create_plugin_provider_manager(tenant_id=tenant_id)
        configurations = provider_manager.get_configurations(tenant_id)
        self._models = {
            model_type: configurations.get_models(model_type=model_type, only_active=False)
            for model_type in (ModelType.TEXT_EMBEDDING, ModelType.RERANK, ModelType.LLM)
        }

    @staticmethod
    def _provider_id(provider: str) -> str | None:
        try:
            return str(ModelProviderID(provider))
        except ValueError:
            return None

    def _match(self, model_type: ModelType, choice: KnowledgeFSUpgradeModelChoice) -> ModelWithProviderEntity | None:
        provider_id = self._provider_id(choice.provider)
        if provider_id is None:
            return None
        return next(
            (
                item
                for item in self._models[model_type]
                if item.model == choice.model and self._provider_id(item.provider.provider) == provider_id
            ),
            None,
        )

    def _unavailable_reason(
        self, model_type: ModelType, choice: KnowledgeFSUpgradeModelChoice
    ) -> KnowledgeFSUpgradeModelUnavailableReason | None:
        """Map a configured model to its unavailable reason without changing provider state."""
        model = self._match(model_type, choice)
        if model is None:
            return "not_found"
        match model.status:
            case ModelStatus.ACTIVE:
                return "deprecated" if model.deprecated else None
            case ModelStatus.NO_CONFIGURE:
                return "no-configure"
            case ModelStatus.QUOTA_EXCEEDED:
                return "quota-exceeded"
            case ModelStatus.NO_PERMISSION:
                return "no-permission"
            case ModelStatus.CREDENTIAL_REMOVED:
                return "credential-removed"
            case _:
                return "disabled"

    def _recommend(
        self,
        model_type: ModelType,
        *,
        legacy: KnowledgeFSUpgradeModelChoice | None,
        default: KnowledgeFSUpgradeModelChoice | None,
    ) -> KnowledgeFSUpgradeModelRecommendationResponse:
        if legacy is not None and self._unavailable_reason(model_type, legacy) is None:
            return KnowledgeFSUpgradeModelRecommendationResponse(value=legacy, source="legacy", available=True)
        if default is not None and self._unavailable_reason(model_type, default) is None:
            return KnowledgeFSUpgradeModelRecommendationResponse(
                value=default, source="workspace_default", available=True
            )
        value = default or legacy
        source = "workspace_default" if default is not None else "legacy" if legacy is not None else None
        reason = self._unavailable_reason(model_type, value) if value is not None else "missing"
        return KnowledgeFSUpgradeModelRecommendationResponse(
            value=value, source=source, available=False, unavailable_reason=reason
        )

    def recommend(
        self, preferences: KnowledgeFSUpgradeModelPreferences
    ) -> KnowledgeFSUpgradeModelRecommendationsResponse:
        return KnowledgeFSUpgradeModelRecommendationsResponse(
            embedding=self._recommend(
                ModelType.TEXT_EMBEDDING,
                legacy=preferences.embedding,
                default=preferences.defaults.get(ModelType.TEXT_EMBEDDING),
            ),
            rerank=self._recommend(
                ModelType.RERANK,
                legacy=preferences.rerank,
                default=preferences.defaults.get(ModelType.RERANK),
            ),
            reasoning=self._recommend(ModelType.LLM, legacy=None, default=preferences.defaults.get(ModelType.LLM)),
        )

    def validate(self, models: KnowledgeFSUpgradeModelsPayload) -> KnowledgeFSUpgradeResolvedModels:
        """Resolve all three choices or report each unusable field without creating a job."""
        selected: dict[str, KnowledgeFSModelIntent] = {}
        issues: list[KnowledgeFSUpgradeModelIssueResponse] = []
        for field, model_type, choice in (
            ("embedding", ModelType.TEXT_EMBEDDING, models.embedding),
            ("rerank", ModelType.RERANK, models.rerank),
            ("reasoning", ModelType.LLM, models.reasoning),
        ):
            reason = self._unavailable_reason(model_type, choice)
            if reason is not None:
                issues.append(
                    KnowledgeFSUpgradeModelIssueResponse(
                        field=field, reason=reason, provider=choice.provider, model=choice.model
                    )
                )
            else:
                matched = self._match(model_type, choice)
                assert matched is not None
                selected[field] = model_intent(matched.provider.provider, matched.model)
        if issues:
            raise KnowledgeFSUpgradeModelsUnavailableError(issues)
        return KnowledgeFSUpgradeResolvedModels(
            embedding=selected["embedding"], rerank=selected["rerank"], reasoning=selected["reasoning"]
        )

    def resolve_recommendations(
        self, preferences: KnowledgeFSUpgradeModelPreferences
    ) -> KnowledgeFSUpgradeResolvedModels:
        recommendations = self.recommend(preferences)
        issues = [
            KnowledgeFSUpgradeModelIssueResponse(
                field=field,
                reason=recommendation.unavailable_reason or "missing",
                provider=recommendation.value.provider if recommendation.value else None,
                model=recommendation.value.model if recommendation.value else None,
            )
            for field, recommendation in (
                ("embedding", recommendations.embedding),
                ("rerank", recommendations.rerank),
                ("reasoning", recommendations.reasoning),
            )
            if not recommendation.available
        ]
        if issues:
            raise KnowledgeFSUpgradeModelsUnavailableError(issues)
        assert recommendations.embedding.value is not None
        assert recommendations.rerank.value is not None
        assert recommendations.reasoning.value is not None
        return self.validate(
            KnowledgeFSUpgradeModelsPayload(
                embedding=recommendations.embedding.value,
                rerank=recommendations.rerank.value,
                reasoning=recommendations.reasoning.value,
            )
        )


def publish_upgrade(job_id: str, task_id: str) -> None:
    """Publish a previously claimed checkpoint. Broker failures propagate to release the claim."""
    from tasks.knowledge_fs_upgrade_tasks import run_knowledge_fs_upgrade

    run_knowledge_fs_upgrade.apply_async(kwargs={"job_id": job_id}, task_id=task_id)


def enqueue_upgrade_job(snapshots: UpgradeClaims, tenant_id: str, job_id: str) -> None:
    """Claim queued work once, releasing only our own claim after a broker failure."""

    task_id = str(uuid4())
    if not snapshots.claim_enqueue(tenant_id=tenant_id, job_id=job_id, task_id=task_id):
        return
    try:
        publish_upgrade(job_id, task_id)
    except Exception:
        snapshots.release_enqueue_claim(tenant_id=tenant_id, job_id=job_id, task_id=task_id)
        raise


def _preferred_name(value: object) -> str | None:
    """Read an optional model or provider name from a stored snapshot."""
    return value if isinstance(value, str) else None


def resolve_snapshot_configuration(tenant_id: str, config_snapshot: Mapping[str, object]) -> dict[str, object]:
    """Resolve stored preferences against active models, falling back to the workspace defaults."""
    provider_manager = create_plugin_provider_manager(tenant_id=tenant_id)
    embedding = _resolve_model(
        provider_manager,
        tenant_id=tenant_id,
        model_type=ModelType.TEXT_EMBEDDING,
        preferred_provider=_preferred_name(config_snapshot.get("embedding_model_provider")),
        preferred_model=_preferred_name(config_snapshot.get("embedding_model")),
    )
    retrieval = config_snapshot.get("retrieval_model")
    reranking = retrieval.get("reranking_model") if isinstance(retrieval, Mapping) else None
    reranking_model = reranking if isinstance(reranking, Mapping) else {}
    rerank = _resolve_model(
        provider_manager,
        tenant_id=tenant_id,
        model_type=ModelType.RERANK,
        preferred_provider=_preferred_name(reranking_model.get("reranking_provider_name")),
        preferred_model=_preferred_name(reranking_model.get("reranking_model_name")),
    )
    reasoning = _resolve_model(
        provider_manager,
        tenant_id=tenant_id,
        model_type=ModelType.LLM,
        preferred_provider=None,
        preferred_model=None,
    )
    return build_resolved_configuration(
        config_snapshot,
        KnowledgeFSUpgradeResolvedModels(embedding=embedding, rerank=rerank, reasoning=reasoning),
    )


def _resolve_model(
    provider_manager,
    *,
    tenant_id: str,
    model_type: ModelType,
    preferred_provider: str | None,
    preferred_model: str | None,
) -> KnowledgeFSModelIntent:
    active_models = provider_manager.get_configurations(tenant_id).get_models(model_type=model_type, only_active=True)
    if preferred_provider and preferred_model:
        preferred_provider_id = str(ModelProviderID(preferred_provider))
        for active_model in active_models:
            active_provider_id = str(ModelProviderID(active_model.provider.provider))
            if active_model.model == preferred_model and active_provider_id == preferred_provider_id:
                return model_intent(active_model.provider.provider, active_model.model)
    default = provider_manager.get_default_model(tenant_id=tenant_id, model_type=model_type)
    if default is None:
        raise KnowledgeFSUpgradeError(f"Workspace default {model_type.value} model is unavailable")
    default_provider_id = str(ModelProviderID(default.provider.provider))
    for active_model in active_models:
        if (
            active_model.model == default.model
            and str(ModelProviderID(active_model.provider.provider)) == default_provider_id
        ):
            return model_intent(active_model.provider.provider, active_model.model)
    raise KnowledgeFSUpgradeError(f"Workspace default {model_type.value} model is not active")
