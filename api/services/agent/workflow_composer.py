"""Validate, save, and assemble candidates for Workflow and Snippet Composer."""

from collections.abc import Callable

from domain.app_quota import AppQuotaAllowance
from machinery.context import RequestContext
from models.agent_config_entities import (
    AgentSoulConfig,
    DeclaredOutputConfig,
    WorkflowNodeJobConfig,
    effective_declared_outputs,
)
from models.agent_soul_state import backfill_cli_tool_ids
from services.agent.app_composer import (
    ComposerKnowledgeAuthorization,
    ComposerWorkspaceTools,
    composer_validation_findings,
)
from services.agent.composer_candidates import previous_node_output_candidates, soul_candidates
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.tool_validation import ToolCatalog, require_valid_tools, tool_validation_result, validate_tools
from services.agent.workflow_composer_store import (
    WorkflowComposerCreatedApp,
    WorkflowComposerState,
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
from services.entities.app_entities import AppCreationSettings, CreateAppParams

_PUBLISH_SAVE_STRATEGIES = frozenset(
    {
        ComposerSaveStrategy.SAVE_AS_NEW_VERSION,
        ComposerSaveStrategy.SAVE_AS_NEW_AGENT,
        ComposerSaveStrategy.SAVE_TO_ROSTER,
    }
)


class WorkflowComposerDatasetsMissingError(Exception):
    """The configuration references datasets outside the admitted workspace."""


class WorkflowComposer:
    """Operate on detached Composer state with tenant-scoped saves and reads."""

    def __init__(
        self,
        *,
        store: WorkflowComposerStore,
        workspace_tools: ComposerWorkspaceTools,
        tool_catalog: ToolCatalog,
        authorize_knowledge: ComposerKnowledgeAuthorization,
        authorize_publication_bindings: Callable[[RequestContext, list[str]], None],
        prepare_app_creation: Callable[[str, CreateAppParams], AppCreationSettings],
        resolve_default_model: Callable[[str], tuple[str, str] | None],
        notify_app_created: Callable[[RequestContext, WorkflowComposerCreatedApp], None],
        check_quota: Callable[[str], AppQuotaAllowance],
        retire_displaced_agent: Callable[[RequestContext, str], None],
    ) -> None:
        """Use the store for transactions and invoke discovery and authorization outside them."""
        self._store = store
        self._workspace_tools = workspace_tools
        self._tool_catalog = tool_catalog
        self._authorize_knowledge = authorize_knowledge
        self._authorize_publication_bindings = authorize_publication_bindings
        self._prepare_app_creation = prepare_app_creation
        self._resolve_default_model = resolve_default_model
        self._notify_app_created = notify_app_created
        self._check_quota = check_quota
        self._retire_displaced_agent = retire_displaced_agent

    def save(
        self, context: RequestContext, target: WorkflowComposerTarget, *, node_id: str, payload: ComposerSavePayload
    ) -> dict[str, object]:
        """Authorize the tenant's edit before writing, and run roster creation effects after commit."""
        tenant_id = context.active_workspace_id
        self._store.require_target(tenant_id=tenant_id, target=target)
        if payload.variant != ComposerVariant.WORKFLOW:
            raise ValueError("Workflow composer endpoint only accepts workflow variant")

        soul = payload.agent_soul
        backfill_cli_tool_ids(soul)
        publishes = payload.save_strategy in _PUBLISH_SAVE_STRATEGIES
        if publishes:
            ComposerConfigValidator.validate_publish_payload(payload)
        else:
            ComposerConfigValidator.validate_draft_save_payload(payload)
        if soul is not None:
            self._tool_catalog.require_app_access(tenant_id, soul)
            self._authorize_knowledge(tenant_id=tenant_id, account_id=context.account_id, soul=soul)
            if publishes:
                self._require_datasets(tenant_id, soul)
            if payload.save_strategy in {
                ComposerSaveStrategy.SAVE_AS_NEW_VERSION,
                ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION,
            }:
                require_valid_tools(validate_tools(tenant_id, soul, self._tool_catalog))

        match payload.save_strategy:
            case ComposerSaveStrategy.ADD_CALL_AGENT:
                state = self._store.add_call_agent(
                    tenant_id=tenant_id,
                    target=target,
                    node_id=node_id,
                    account_id=context.account_id,
                    payload=payload,
                )
            case ComposerSaveStrategy.NODE_JOB_ONLY:
                state = self._store.save_node_job(
                    tenant_id=tenant_id,
                    target=target,
                    node_id=node_id,
                    account_id=context.account_id,
                    payload=payload,
                )
            case ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION | ComposerSaveStrategy.SAVE_AS_NEW_VERSION:
                app_id = self._store.version_publication_app_id(
                    tenant_id=tenant_id, target=target, node_id=node_id, payload=payload
                )
                if app_id is not None and soul is not None:
                    self._authorize_bindings(context, soul)
                state = self._store.save_version(
                    tenant_id=tenant_id,
                    target=target,
                    node_id=node_id,
                    account_id=context.account_id,
                    payload=payload,
                    expected_publication_app_id=app_id,
                )
            case ComposerSaveStrategy.SAVE_AS_NEW_AGENT | ComposerSaveStrategy.SAVE_TO_ROSTER:
                state = self._save_roster(context, target, node_id=node_id, payload=payload)
        validation = composer_validation_findings(
            ComposerSavePayload(
                variant=ComposerVariant.WORKFLOW,
                save_strategy=ComposerSaveStrategy.NODE_JOB_ONLY,
                agent_soul=AgentSoulConfig.model_validate(state.agent_soul),
                node_job=WorkflowNodeJobConfig.model_validate(state.node_job),
            )
        )
        return {**render_workflow_composer_state(state), "validation": validation}

    def validate(
        self, context: RequestContext, target: WorkflowComposerTarget, *, payload: ComposerSavePayload
    ) -> dict[str, object]:
        """Authorize the target before checking publish rules and dataset ownership, without writing."""
        tenant_id = context.active_workspace_id
        self._store.require_target(tenant_id=tenant_id, target=target)
        ComposerConfigValidator.validate_publish_payload(payload)
        if payload.agent_soul is not None:
            self._tool_catalog.require_app_access(tenant_id, payload.agent_soul)
            self._require_datasets(tenant_id, payload.agent_soul)
        issues = (
            validate_tools(context.active_workspace_id, payload.agent_soul, self._tool_catalog)
            if payload.agent_soul
            else []
        )
        return {**tool_validation_result(issues), **composer_validation_findings(payload)}

    def _require_datasets(self, tenant_id: str, soul: AgentSoulConfig) -> None:
        """Require any explicitly referenced Classic Knowledge datasets to belong to the tenant."""
        if ids := soul.knowledge.dataset_ids():
            missing = self._store.missing_composer_datasets(tenant_id=tenant_id, dataset_ids=ids)
            if missing:
                raise WorkflowComposerDatasetsMissingError(
                    "knowledge_dataset_not_found: knowledge sets reference missing or out-of-scope datasets: "
                    + ", ".join(missing)
                )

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

    def _save_roster(
        self, context: RequestContext, target: WorkflowComposerTarget, *, node_id: str, payload: ComposerSavePayload
    ) -> WorkflowComposerState:
        """Prepare the authorized roster copy, commit it with the draft, then notify and retire."""
        tenant_id = context.active_workspace_id
        source = self._store.roster_save_source(tenant_id=tenant_id, target=target, node_id=node_id, payload=payload)
        self._tool_catalog.require_app_access(tenant_id, source.soul)
        require_valid_tools(validate_tools(tenant_id, source.soul, self._tool_catalog))
        self._authorize_bindings(context, source.soul)
        quota = self._check_quota(tenant_id)
        settings = self._prepare_app_creation(tenant_id, source.params)
        default_model = self._resolve_default_model(tenant_id)
        saved = self._store.save_roster(
            tenant_id=tenant_id,
            target=target,
            node_id=node_id,
            account_id=context.account_id,
            payload=payload,
            source=source,
            settings=settings,
            default_model=default_model,
            quota=quota,
        )
        try:
            self._notify_app_created(context, saved.created_app)
        finally:
            # Attempt retirement after the binding commits, including when notification fails.
            if saved.displaced_inline_agent_id is not None:
                self._retire_displaced_agent(context, saved.displaced_inline_agent_id)
        return saved.state

    def _authorize_bindings(self, context: RequestContext, soul: AgentSoulConfig) -> None:
        """Authorize every space that the roster App will bind, including inherited selections."""
        if ids := [binding.control_space_id for binding in soul.knowledge.spaces]:
            self._authorize_publication_bindings(context, ids)
