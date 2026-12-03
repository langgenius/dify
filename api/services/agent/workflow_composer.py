"""Validate configuration and assemble candidates for Workflow and Snippet Composer."""

from machinery.context import RequestContext
from models.agent_config_entities import DeclaredOutputConfig, effective_declared_outputs
from services.agent.app_composer import ComposerWorkspaceTools, composer_validation_findings
from services.agent.composer_candidates import previous_node_output_candidates, soul_candidates
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.workflow_composer_store import WorkflowComposerStore, WorkflowComposerTarget
from services.entities.agent_entities import ComposerCandidatesResponse, ComposerSavePayload, ComposerVariant


class WorkflowComposerDatasetsMissingError(Exception):
    """The configuration references datasets outside the admitted workspace."""


class WorkflowComposer:
    """Operate on detached Composer metadata and discover tools outside database sessions."""

    def __init__(self, *, store: WorkflowComposerStore, workspace_tools: ComposerWorkspaceTools) -> None:
        """Accept a workspace-scoped store and a tool discovery capability."""
        self._store = store
        self._workspace_tools = workspace_tools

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
