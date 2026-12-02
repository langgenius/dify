"""Validate, save, and assemble candidates for Workflow and Snippet Composer."""

from typing import Protocol

from machinery.context import RequestContext
from models.agent_config_entities import DeclaredOutputConfig, effective_declared_outputs
from models.agent_soul_state import backfill_cli_tool_ids
from services.agent.app_composer import (
    ComposerKnowledgeAuthorization,
    ComposerWorkspaceTools,
    composer_validation_findings,
)
from services.agent.composer_candidates import previous_node_output_candidates, soul_candidates
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.workflow_composer_store import (
    WorkflowComposerStore,
    WorkflowComposerTarget,
    render_workflow_composer_state,
)
from services.entities.agent_entities import (
    ComposerCandidatesResponse,
    ComposerSavePayload,
    ComposerSaveStrategy,
    ComposerVariant,
)


class WorkflowComposerDatasetsMissingError(Exception):
    """The configuration references datasets outside the admitted workspace."""


class LegacyWorkflowComposerSave(Protocol):
    def __call__(
        self, context: RequestContext, target: WorkflowComposerTarget, *, node_id: str, payload: ComposerSavePayload
    ) -> dict[str, object]:
        """Persist a save strategy that still requires the legacy Composer transaction."""
        ...


class WorkflowComposer:
    """Operate on detached Composer state with tenant-scoped saves and reads."""

    def __init__(
        self,
        *,
        store: WorkflowComposerStore,
        workspace_tools: ComposerWorkspaceTools,
        authorize_knowledge: ComposerKnowledgeAuthorization,
        legacy_save: LegacyWorkflowComposerSave,
    ) -> None:
        """Use the store for transactions and invoke discovery and authorization outside them."""
        self._store = store
        self._workspace_tools = workspace_tools
        self._authorize_knowledge = authorize_knowledge
        self._legacy_save = legacy_save

    def save(
        self, context: RequestContext, target: WorkflowComposerTarget, *, node_id: str, payload: ComposerSavePayload
    ) -> dict[str, object]:
        """Persist the node using the transaction path for its requested save strategy."""
        if payload.save_strategy == ComposerSaveStrategy.NODE_JOB_ONLY:
            return self._save_node_job(context, target, node_id=node_id, payload=payload)
        return self._legacy_save(context, target, node_id=node_id, payload=payload)

    def validate(
        self, context: RequestContext, target: WorkflowComposerTarget, *, payload: ComposerSavePayload
    ) -> dict[str, object]:
        """Authorize the target before checking publish rules and dataset ownership, without writing."""
        tenant_id = context.active_workspace_id
        self._store.require_target(tenant_id=tenant_id, target=target)
        ComposerConfigValidator.validate_publish_payload(payload)
        if payload.agent_soul is not None and (dataset_ids := payload.agent_soul.knowledge.dataset_ids()):
            missing = self._store.missing_composer_datasets(tenant_id=tenant_id, dataset_ids=dataset_ids)
            if missing:
                raise WorkflowComposerDatasetsMissingError(
                    "knowledge_dataset_not_found: knowledge sets reference missing or out-of-scope datasets: "
                    + ", ".join(missing)
                )
        return {"result": "success", "errors": [], **composer_validation_findings(payload)}

    def candidates(
        self, context: RequestContext, target: WorkflowComposerTarget, *, node_id: str
    ) -> ComposerCandidatesResponse:
        """Combine the editor's scoped draft metadata with tools after the store returns."""
        tenant_id = context.active_workspace_id
        account_id = context.account_id
        source = self._store.candidate_source(
            tenant_id=tenant_id, target=target, node_id=node_id, account_id=account_id
        )

        def declared_outputs(upstream_id: str) -> list[DeclaredOutputConfig] | None:
            """Resolve outputs from the upstream Agent job, or fall back to recorded variables."""
            job = source.upstream_jobs.get(upstream_id)
            return (
                list(effective_declared_outputs(job.declared_outputs, job.output_routes)) if job is not None else None
            )

        outputs, outputs_truncated = previous_node_output_candidates(
            graph=source.graph,
            node_id=node_id,
            declared_outputs_loader=declared_outputs,
            draft_variables_loader=lambda upstream_id: source.draft_variables.get(upstream_id, []),
            system_variables_loader=lambda: source.system_variables,
        )
        soul_lists, soul_truncated = soul_candidates(
            agent_soul=source.agent_soul,
            dataset_lookup=lambda _ids: source.datasets,
            workspace_tools_loader=lambda: self._workspace_tools(tenant_id=tenant_id, user_id=account_id),
        )
        contacts = source.node_job.human_contacts if source.node_job is not None else []
        return ComposerCandidatesResponse(
            variant=ComposerVariant.WORKFLOW,
            allowed_node_job_candidates={
                "previous_node_outputs": outputs,
                "declare_output_types": ["string", "number", "object", "array", "boolean", "file"],
                "human_contacts": [contact.model_dump(exclude_none=True) for contact in contacts],
            },
            allowed_soul_candidates=soul_lists,
            truncated=outputs_truncated or soul_truncated,
        )

    def _save_node_job(
        self,
        context: RequestContext,
        target: WorkflowComposerTarget,
        *,
        node_id: str,
        payload: ComposerSavePayload,
    ) -> dict[str, object]:
        """Persist an authorized node-job edit and return its committed Composer state."""
        tenant_id = context.active_workspace_id
        self._store.require_target(tenant_id=tenant_id, target=target)
        if payload.variant != ComposerVariant.WORKFLOW:
            raise ValueError("Workflow composer endpoint only accepts workflow variant")

        backfill_cli_tool_ids(payload.agent_soul)
        ComposerConfigValidator.validate_draft_save_payload(payload)
        if payload.agent_soul is not None:
            self._authorize_knowledge(
                tenant_id=tenant_id,
                account_id=context.account_id,
                soul=payload.agent_soul,
            )

        validation = composer_validation_findings(payload)
        state = self._store.save_node_job(
            tenant_id=tenant_id,
            target=target,
            node_id=node_id,
            account_id=context.account_id,
            payload=payload,
        )
        return {**render_workflow_composer_state(state), "validation": validation}
