"""Agent V2 target preparation for dataset evaluation runs."""

from __future__ import annotations

from collections.abc import Callable

from dify_agent.protocol import CreateExecutionBindingRequest, CreateExecutionBindingResponse

from core.agent.workspace import WorkspaceOwnerScope
from core.app.apps.agent_app.runtime_request_builder import (
    AgentAppRuntimeBuildContext,
    AgentAppRuntimeRequest,
    AgentAppRuntimeRequestBuilder,
)
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.credit_usage import CreditUsageAppType
from models.agent import AgentConfigVersionKind, AgentWorkspaceOwnerType
from models.agent_config_entities import AgentSoulConfig
from services.agent.evaluation_target_store import AgentEvaluationTargetStore, ResolvedAgentEvaluationTarget
from services.agent.workspace_binding_store import CreatedWorkspaceBinding
from services.agent.workspace_service import AgentWorkspaceService


class AgentEvaluationTargetService:
    """Resolve an immutable Agent snapshot and its isolated row workspace."""

    @staticmethod
    def resolve_active_snapshot(
        *,
        store: AgentEvaluationTargetStore,
        tenant_id: str,
        agent_id: str,
        snapshot_id: str | None = None,
    ) -> ResolvedAgentEvaluationTarget:
        """Resolve and validate the immutable Agent snapshot used for evaluation.

        Preconditions: ``store`` reads within the caller's transaction scope for ``tenant_id``.
        Postconditions: returns a detached ``ResolvedAgentEvaluationTarget`` with a configured
        model on ``agent_soul``; raises ``ValueError`` when the target, publication, snapshot,
        runtime App, or Soul model is missing.
        """
        snapshot = store.load_target_snapshot(
            tenant_id=tenant_id,
            agent_id=agent_id,
            snapshot_id=snapshot_id,
        )
        agent_soul = AgentSoulConfig.model_validate(snapshot.config_snapshot)
        if agent_soul.model is None:
            raise ValueError("The Agent evaluation target must configure a model.")
        return ResolvedAgentEvaluationTarget(
            agent_id=snapshot.agent_id,
            agent_name=snapshot.agent_name,
            app_id=snapshot.app_id,
            config_snapshot_id=snapshot.config_snapshot_id,
            home_snapshot_id=snapshot.home_snapshot_id,
            agent_soul=agent_soul,
        )

    @staticmethod
    def ensure_row_binding(
        *,
        store: AgentEvaluationTargetStore,
        allocate: Callable[[CreateExecutionBindingRequest], CreateExecutionBindingResponse],
        target: ResolvedAgentEvaluationTarget,
        tenant_id: str,
        run_item_id: str,
        binding_id: str | None,
    ) -> CreatedWorkspaceBinding:
        """Reuse a matching active evaluation row binding or allocate and stage a new one.

        Preconditions: ``store`` participates in the evaluation run item's transaction and
        ``allocate`` provisions a backend execution binding when reuse is not possible.
        Postconditions: returns a detached ``CreatedWorkspaceBinding``; if allocated, stages
        the binding and workspace rows through ``store`` for the caller to commit atomically.
        """
        scope = WorkspaceOwnerScope(
            tenant_id=tenant_id,
            app_id=target.app_id,
            owner_type=AgentWorkspaceOwnerType.EVALUATION_RUN_ITEM,
            owner_id=run_item_id,
        )
        if binding_id:
            existing = store.find_matching_row_binding(
                scope=scope,
                agent_id=target.agent_id,
                binding_id=binding_id,
                base_home_snapshot_id=target.home_snapshot_id,
                agent_config_version_id=target.config_snapshot_id,
                agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
            )
            if existing is not None:
                return existing

        return AgentWorkspaceService.create_binding(
            store=store,
            allocate=allocate,
            scope=scope,
            agent_id=target.agent_id,
            base_home_snapshot_id=target.home_snapshot_id,
            agent_config_version_id=target.config_snapshot_id,
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        )

    @staticmethod
    def build_runtime_request(
        *,
        target: ResolvedAgentEvaluationTarget,
        tenant_id: str,
        account_id: str,
        run_item_id: str,
        binding_id: str,
        backend_binding_ref: str,
        query: str,
        idempotency_key: str,
    ) -> AgentAppRuntimeRequest:
        """Assemble the Agent backend run request for one evaluation dataset row.

        Preconditions: ``target`` is a validated snapshot and ``binding_id`` /
        ``backend_binding_ref`` identify the row's isolated execution binding.
        Postconditions: returns an ``AgentAppRuntimeRequest`` without performing database writes.
        """
        return AgentAppRuntimeRequestBuilder().build(
            AgentAppRuntimeBuildContext(
                dify_context=DifyRunContext(
                    tenant_id=tenant_id,
                    app_id=target.app_id,
                    user_id=account_id,
                    user_from=UserFrom.ACCOUNT,
                    invoke_from=InvokeFrom.DEBUGGER,
                    app_type=CreditUsageAppType.AGENT_V2,
                ),
                agent_id=target.agent_id,
                agent_config_snapshot_id=target.config_snapshot_id,
                agent_soul=target.agent_soul,
                conversation_id=run_item_id,
                user_query=query,
                idempotency_key=idempotency_key,
                binding_id=binding_id,
                backend_binding_ref=backend_binding_ref,
                capture_available_tools=True,
            )
        )


__all__ = ["AgentEvaluationTargetService", "ResolvedAgentEvaluationTarget"]
