"""Reuse Composer validation for Build without retaining a session across enterprise calls."""

from machinery.context import RequestContext
from models.agent_config_entities import AgentSoulConfig
from models.agent_soul_state import backfill_cli_tool_ids
from services.agent.build_session_store import (
    AgentBuildInvalidConfigError,
    AgentBuildPlaintextSecretError,
    AgentBuildSoulLockedError,
)
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.errors import AgentSoulLockedError, InvalidComposerConfigError, PlaintextSecretNotAllowedError
from services.agent.knowledge_spaces import AgentKnowledgeAuthorization
from services.agent.tool_validation import ToolCatalog, require_valid_tools, validate_tools
from services.entities.agent_entities import ComposerSavePayload, ComposerSaveStrategy, ComposerVariant


class AgentBuildConfigGateway:
    def __init__(self, *, knowledge: AgentKnowledgeAuthorization, tool_catalog: ToolCatalog) -> None:
        """Authorize workspace-owned knowledge references through the shared use case."""
        self._knowledge = knowledge
        self._tool_catalog = tool_catalog

    def prepare_save(self, context: RequestContext, payload: ComposerSavePayload) -> dict[str, object]:
        """Require and validate a draft Soul, retaining omitted fields for persistence."""
        soul = payload.agent_soul
        if soul is None:
            raise AgentBuildInvalidConfigError("agent_soul is required")
        backfill_cli_tool_ids(soul)
        try:
            ComposerConfigValidator.validate_draft_save_payload(payload)
            self._tool_catalog.require_app_access(context.active_workspace_id, soul)
            self._knowledge.authorize(
                tenant_id=context.active_workspace_id,
                account_id=context.account_id,
                soul=soul,
            )
        except PlaintextSecretNotAllowedError as exc:
            raise AgentBuildPlaintextSecretError(exc.description) from exc
        except AgentSoulLockedError as exc:
            raise AgentBuildSoulLockedError(exc.description) from exc
        except InvalidComposerConfigError as exc:
            raise AgentBuildInvalidConfigError(exc.description) from exc
        preserved_if_omitted = {"config_files", "call_agents", "allow_temporary_agents", "prompt"}
        exclude = preserved_if_omitted - soul.model_fields_set
        return soul.model_dump(mode="json", exclude=exclude)

    def validate_apply(self, context: RequestContext, agent_soul: dict[str, object]) -> None:
        """Validate the detached Soul with publish rules and authorize all of its knowledge references."""
        soul = AgentSoulConfig.model_validate(agent_soul)
        try:
            ComposerConfigValidator.validate_publish_payload(
                ComposerSavePayload(
                    variant=ComposerVariant.AGENT_APP,
                    agent_soul=soul,
                    save_strategy=ComposerSaveStrategy.SAVE_AS_NEW_VERSION,
                )
            )
            require_valid_tools(validate_tools(context.active_workspace_id, soul, self._tool_catalog))
            self._tool_catalog.require_app_access(context.active_workspace_id, soul)
            self._knowledge.authorize(
                tenant_id=context.active_workspace_id,
                account_id=context.account_id,
                soul=soul,
                check_datasets=True,
            )
        except InvalidComposerConfigError as exc:
            raise AgentBuildInvalidConfigError(exc.description) from exc
        except PlaintextSecretNotAllowedError as exc:
            raise AgentBuildPlaintextSecretError(exc.description) from exc
