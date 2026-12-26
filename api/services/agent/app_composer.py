"""Standalone Agent Composer operations and published preview projection."""

from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from functools import partial
from typing import Protocol

from machinery.context import RequestContext
from models.agent_config_entities import AgentSoulConfig
from models.agent_soul_state import agent_soul_has_model, backfill_cli_tool_ids
from services.agent.app_composer_store import (
    AgentAppComposerStore,
    AgentComposerState,
    AgentPublication,
    AgentPublicationModelMissingError,
)
from services.agent.composer_candidates import soul_candidates
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.dsl_entities import AgentPackage, make_portable_agent_soul
from services.agent.errors import InvalidComposerConfigError
from services.agent.tool_validation import ToolCatalog, require_valid_tools, tool_validation_result, validate_tools
from services.entities.agent_entities import (
    ComposerCandidatesResponse,
    ComposerSavePayload,
    ComposerSaveStrategy,
    ComposerVariant,
)


class ComposerKnowledgeAuthorization(Protocol):
    def __call__(self, *, tenant_id: str, account_id: str, soul: AgentSoulConfig) -> None:
        """Authorize the account to read and query each configured knowledge space."""
        ...


class ComposerWorkspaceTools(Protocol):
    def __call__(self, *, tenant_id: str, user_id: str) -> list[dict[str, object]]:
        """List workspace plugin tool candidates, with an empty list on provider outage."""
        ...


@dataclass(frozen=True, slots=True)
class AgentComposerSaveResult:
    state: AgentComposerState
    validation: dict[str, object]


@dataclass(frozen=True, slots=True)
class DraftProblems:
    """``publishing`` says why publishing would be refused, ``mentions`` which prompt mentions name nothing."""

    publishing: list[str]
    mentions: list[str]


def _require_model(soul: AgentSoulConfig) -> None:
    if not agent_soul_has_model(soul):
        raise AgentPublicationModelMissingError("The Agent has no model.")


class AgentAppComposer:
    """Operate on the shared draft within the workspace admitted by the caller."""

    def __init__(
        self,
        *,
        store: AgentAppComposerStore,
        authorize_knowledge: ComposerKnowledgeAuthorization,
        workspace_tools: ComposerWorkspaceTools,
        tool_catalog: ToolCatalog,
        authorize_publication_bindings: ComposerKnowledgeAuthorization,
    ) -> None:
        """Accept a store that detaches results and integrations callable after it closes its session."""
        self._store = store
        self._authorize_knowledge = authorize_knowledge
        self._workspace_tools = workspace_tools
        self._tool_catalog = tool_catalog
        self._authorize_publication_bindings = authorize_publication_bindings

    def get(self, context: RequestContext, agent_id: str) -> AgentComposerState:
        """Read the requested Agent's effective configuration without creating a draft."""
        return self._store.get_composer(tenant_id=context.active_workspace_id, agent_id=agent_id)

    def save(self, context: RequestContext, agent_id: str, payload: ComposerSavePayload) -> AgentComposerSaveResult:
        """Save a full draft or incrementally add a candidate in the admitted scope.

        The caller has current edit access. Full saves authorize supplied
        knowledge and use the expected revision; Add requests mutate only the
        candidate list. Conflicts and invalid Add requests preserve draft state.
        """
        if payload.variant != ComposerVariant.AGENT_APP:
            raise ValueError("Agent composer endpoint only accepts agent_app variant")
        if payload.save_strategy == ComposerSaveStrategy.ADD_CALL_AGENT:
            return self._add_call_agent(context, agent_id, payload)
        if payload.save_strategy != ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION:
            raise InvalidComposerConfigError(
                "Agent composer only saves the normal draft. Use the publish endpoint to create a version."
            )
        soul = payload.agent_soul
        if soul is None:
            raise ValueError("agent_soul is required")
        backfill_cli_tool_ids(soul)
        ComposerConfigValidator.validate_draft_save_payload(payload)
        self._tool_catalog.require_app_access(context.active_workspace_id, soul)
        self._authorize_knowledge(tenant_id=context.active_workspace_id, account_id=context.account_id, soul=soul)
        state = self._store.save_composer(
            tenant_id=context.active_workspace_id,
            agent_id=agent_id,
            account_id=context.account_id,
            soul=soul,
            expected_config_revision=payload.expected_config_revision,
        )
        validation = composer_validation_findings(
            ComposerSavePayload(
                variant=ComposerVariant.AGENT_APP,
                save_strategy=ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION,
                agent_soul=AgentSoulConfig.model_validate(state.agent_soul),
            )
        )
        return AgentComposerSaveResult(state, validation)

    def _add_call_agent(
        self, context: RequestContext, agent_id: str, payload: ComposerSavePayload
    ) -> AgentComposerSaveResult:
        """Add one explicit target without accepting or writing a full Soul.

        The admitted payload identifies an operation and its read revision.
        Persistence validates or replays it under the Agent lock. The response
        always reflects the latest committed draft, including after a removal.
        """
        if (
            payload.candidate_agent_id is None
            or not payload.idempotency_key
            or payload.expected_config_revision is None
        ):
            raise InvalidComposerConfigError(
                "Adding a Call agent requires a target, operation key, and config revision."
            )
        state = self._store.add_call_agent(
            tenant_id=context.active_workspace_id,
            agent_id=agent_id,
            account_id=context.account_id,
            candidate_agent_id=str(payload.candidate_agent_id),
            operation_key=payload.idempotency_key,
            expected_revision=payload.expected_config_revision,
            candidate_kind=payload.candidate_kind,
        )
        validation = composer_validation_findings(
            ComposerSavePayload(
                variant=ComposerVariant.AGENT_APP,
                save_strategy=ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION,
                agent_soul=AgentSoulConfig.model_validate(state.agent_soul),
            )
        )
        return AgentComposerSaveResult(state, validation)

    def validate(self, context: RequestContext, agent_id: str, payload: ComposerSavePayload) -> dict[str, object]:
        """Require readable Composer state and validate publish rules without persisting changes."""
        self.get(context, agent_id)
        ComposerConfigValidator.validate_publish_payload(payload)
        if payload.agent_soul is not None:
            self._tool_catalog.require_app_access(context.active_workspace_id, payload.agent_soul)
            self._validate_datasets(context.active_workspace_id, payload.agent_soul)
        issues = (
            validate_tools(context.active_workspace_id, payload.agent_soul, self._tool_catalog)
            if payload.agent_soul
            else []
        )
        return {**tool_validation_result(issues), **composer_validation_findings(payload)}

    def _validate_datasets(self, tenant_id: str, soul: AgentSoulConfig) -> None:
        """Reject missing or foreign datasets when validating or publishing a configuration."""
        ids = soul.knowledge.dataset_ids()
        if ids:
            missing = self._store.missing_composer_datasets(tenant_id=tenant_id, dataset_ids=ids)
            if missing:
                raise InvalidComposerConfigError(
                    "knowledge_dataset_not_found: knowledge sets reference missing or out-of-scope datasets: "
                    + ", ".join(missing)
                )

    def publish(self, context: RequestContext, agent_id: str, version_note: str | None) -> AgentPublication:
        """Validate and authorize a detached draft before attempting to publish it atomically.

        Persistence rechecks the exact source and direct Call references under
        the publication lock. Rejected or incomplete delegation checks preserve
        both the editable draft and all existing published versions.
        """
        tenant_id = context.active_workspace_id
        source = self._store.prepare_publication(tenant_id=tenant_id, agent_id=agent_id)
        soul = AgentSoulConfig.model_validate(source.soul)
        ComposerConfigValidator.validate_publish_payload(
            ComposerSavePayload(
                variant=ComposerVariant.AGENT_APP,
                agent_soul=soul,
                save_strategy=ComposerSaveStrategy.SAVE_AS_NEW_VERSION,
                version_note=version_note,
            )
        )
        self._tool_catalog.require_app_access(tenant_id, soul)
        for rule in self._publication_rules(tenant_id, soul):
            rule()
        if source.knowledge_app_id is None and soul.knowledge.spaces:
            raise InvalidComposerConfigError(
                "knowledge_fs_app_required: Agent Knowledge Base access requires an app-backed Agent"
            )
        self._authorize_publication_bindings(tenant_id=tenant_id, account_id=context.account_id, soul=soul)
        return self._store.publish_composer(
            tenant_id=tenant_id,
            agent_id=agent_id,
            account_id=context.account_id,
            source=source,
            version_note=version_note,
        )

    def _publication_rules(self, tenant_id: str, soul: AgentSoulConfig) -> tuple[Callable[[], None], ...]:
        """What publishing needs beyond the configuration rules. Each raises its own error."""
        return (
            partial(_require_model, soul),
            partial(self._validate_datasets, tenant_id, soul),
            partial(self._require_valid_tools, tenant_id, soul),
        )

    def _require_valid_tools(self, tenant_id: str, soul: AgentSoulConfig) -> None:
        require_valid_tools(validate_tools(tenant_id, soul, self._tool_catalog))

    def authorize_knowledge(self, context: RequestContext, agent: AgentPackage) -> None:
        """Raise InvalidComposerConfigError unless the caller may use every knowledge space the Agent asks for."""
        self._authorize_knowledge(tenant_id=context.active_workspace_id, account_id=context.account_id, soul=agent.soul)

    def require_app_access(self, context: RequestContext, agent: AgentPackage) -> None:
        """Raise InvalidComposerConfigError when a tool setting names an App outside the workspace."""
        self._tool_catalog.require_app_access(context.active_workspace_id, agent.soul)

    def draft_problems(
        self, context: RequestContext, agent: AgentPackage, *, shared_skills: Collection[str]
    ) -> DraftProblems:
        """What a draft that is safe to save still lacks. A forecast: publishing checks again. Writes nothing."""
        soul = agent.soul
        payload = ComposerSavePayload(
            variant=ComposerVariant.AGENT_APP,
            agent_soul=soul,
            save_strategy=ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION,
        )
        publishing = ComposerConfigValidator.publish_problems(payload)
        for rule in self._publication_rules(context.active_workspace_id, soul):
            try:
                rule()
            except AgentPublicationModelMissingError as error:
                publishing.append(str(error))
            except InvalidComposerConfigError as error:
                publishing.append(error.description or "")
        mentions = ComposerConfigValidator.mention_problems(soul, shared_skills=shared_skills)
        return DraftProblems(publishing=publishing, mentions=mentions)

    def candidates(self, context: RequestContext, agent_id: str) -> ComposerCandidatesResponse:
        """Combine detached dataset and Soul data with workspace tools outside the read session."""
        source = self._store.get_composer_candidates(tenant_id=context.active_workspace_id, agent_id=agent_id)
        lists, truncated = soul_candidates(
            agent_soul=source.soul,
            dataset_lookup=lambda ids: source.datasets,
            workspace_tools_loader=lambda: self._workspace_tools(
                tenant_id=context.active_workspace_id, user_id=context.account_id
            ),
        )
        return ComposerCandidatesResponse(
            variant=ComposerVariant.AGENT_APP,
            allowed_soul_candidates=lists,
            truncated=truncated,
        )


def composer_validation_findings(payload: ComposerSavePayload) -> dict[str, object]:
    """Report nonblocking mention findings for the supplied configuration."""
    soul = payload.agent_soul
    ids = {binding.id for binding in (*soul.knowledge.sets, *soul.knowledge.spaces)} if soul else None
    return ComposerConfigValidator.collect_soft_findings(payload, existing_knowledge_set_ids=ids)


def redact_published_agent_composer(state: AgentComposerState) -> AgentComposerState:
    """Return public Composer state with asset references intact and runtime values removed.

    Accept the detached published state rather than editable Composer state.
    Raise ValueError when its Soul cannot be validated.
    """
    soul = make_portable_agent_soul(AgentSoulConfig.model_validate(state.agent_soul))
    # Export portability alone does not remove plaintext runtime values.
    soul.env = type(soul.env)()
    soul.human = type(soul.human)()
    soul.sandbox = type(soul.sandbox)()
    soul.memory = type(soul.memory)()
    for tool in soul.tools.dify_tools:
        tool.runtime_parameters = {}
    for cli_tool in soul.tools.cli_tools:
        cli_tool.env = type(cli_tool.env)()
        cli_tool.invoke_metadata = {}

    snapshot = state.active_config_snapshot
    return replace(
        state,
        agent_soul=soul.model_dump(mode="json"),
        chat_endpoint=None,
        active_config_snapshot=replace(snapshot, created_by=None) if snapshot is not None else None,
    )
