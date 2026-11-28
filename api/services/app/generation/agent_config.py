"""Agent configuration values needed to prepare and execute an Agent App turn."""

from dataclasses import dataclass
from typing import Protocol

from models.agent_config_entities import AgentSoulConfig
from services.agent.agent_config_contracts import AgentConfigVersionKind


@dataclass(frozen=True)
class AgentAppConfiguration:
    agent_id: str
    version_id: str
    version_kind: AgentConfigVersionKind
    soul: AgentSoulConfig
    home_snapshot_id: str | None


class AgentAppConfigurations(Protocol):
    def resolve(
        self,
        *,
        tenant_id: str,
        app_id: str,
        account_id: str | None,
        debug: bool,
        draft_type: str | None,
        conversation_id: str | None,
        form_id: str | None = None,
    ) -> AgentAppConfiguration: ...

    def version(
        self,
        *,
        tenant_id: str,
        app_id: str,
        agent_id: str,
        version_id: str,
        version_kind: AgentConfigVersionKind,
        account_id: str | None,
    ) -> AgentAppConfiguration: ...
