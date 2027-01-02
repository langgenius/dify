"""Shared KnowledgeFS layer mapping for Agent App and Workflow AgentV2."""

from __future__ import annotations

from typing import Protocol

from dify_agent.layers.knowledge_fs import DifyKnowledgeFsLayerConfig
from dify_agent.protocol.knowledge_fs import KnowledgeFsBinding, KnowledgeFsError

from configs import dify_config
from core.app.entities.app_invoke_entities import DifyRunContext
from core.app.llm.model_access import DifyModelFactory
from graphon.model_runtime.entities.model_entities import AIModelEntity, ModelFeature
from models.agent_config_entities import AgentSoulConfig


class _SchemaModelInstance(Protocol):
    def get_model_schema(self) -> AIModelEntity: ...


class _ModelInstanceFactory(Protocol):
    def init_model_instance(self, provider_name: str, model_name: str, /) -> _SchemaModelInstance: ...


class KnowledgeModelFactoryProvider(Protocol):
    """Callable protocol for creating a model factory bound to a run context."""

    def __call__(self, *, run_context: DifyRunContext) -> _ModelInstanceFactory: ...


def build_knowledge_fs_layer_config(
    agent_soul: AgentSoulConfig,
    *,
    run_context: DifyRunContext,
    model_factory: KnowledgeModelFactoryProvider | None = None,
) -> DifyKnowledgeFsLayerConfig | None:
    """Map Agent Soul KnowledgeFS bindings into runtime layer configuration.

    Preconditions: ``agent_soul`` is validated and ``run_context`` belongs to
    the active tenant.
    Postconditions: Returns ``None`` when no KnowledgeFS spaces are configured;
    otherwise resolves model vision support via ``model_factory`` and returns
    the validated ``DifyKnowledgeFsLayerConfig``.
    """
    if not agent_soul.knowledge.spaces:
        return None
    if any(space.is_missing for space in agent_soul.knowledge.spaces):
        raise KnowledgeFsError("KNOWLEDGE_REBIND_REQUIRED", "Reselect imported or unavailable Agent Knowledge Bases.")
    if not dify_config.AGENT_SHELL_ENABLED:
        raise KnowledgeFsError(
            "KNOWLEDGE_SHELL_UNAVAILABLE", "Agent Knowledge Base CLI requires the Agent sandbox shell.", 503
        )
    if not agent_soul.model:
        raise KnowledgeFsError(
            "KNOWLEDGE_MODEL_REQUIRED", "Select an Agent model before using an Agent Knowledge Base."
        )
    resolved_model_factory: KnowledgeModelFactoryProvider = model_factory or DifyModelFactory
    schema = (
        resolved_model_factory(run_context=run_context)
        .init_model_instance(
            agent_soul.model.model_provider,
            agent_soul.model.model,
        )
        .get_model_schema()
    )
    return DifyKnowledgeFsLayerConfig(
        spaces=[
            KnowledgeFsBinding(
                id=space.id,
                control_space_id=space.control_space_id,
                name=space.name,
                description=space.description,
            )
            for space in agent_soul.knowledge.spaces
        ],
        agent_supports_vision=ModelFeature.VISION in (schema.features or []),
    )
