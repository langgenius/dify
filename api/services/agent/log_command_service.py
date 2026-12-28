"""Record Console read receipts for Agent log messages."""

from typing import Protocol

from machinery.context import RequestContext
from services.agent.observability_contracts import AGENT_LOG_DEBUGGER_SOURCE, AgentLogMessagePage


class AgentLogCommandStore(Protocol):
    def mark_log_read(self, context: RequestContext, *, agent_id: str, app_id: str, conversation_id: str) -> None:
        """Recheck the Agent's runtime App and record the first read in one workspace-scoped transaction.

        Raise AgentObservabilityNotFoundError for a missing or changed binding.
        Update only unread conversations owned by this App, preserving the
        first receipt under concurrent reads and the conversation's sort position.
        """
        ...


class AgentLogCommandService:
    def __init__(self, *, store: AgentLogCommandStore) -> None:
        self._store = store

    def mark_console_read(self, context: RequestContext, page: AgentLogMessagePage) -> None:
        """Record a successfully rendered page only if it contains a non-debug WebApp message.

        Propagate AgentObservabilityNotFoundError if the runtime binding is no longer valid.
        """
        if any(source != AGENT_LOG_DEBUGGER_SOURCE for source in page.webapp_sources):
            self._store.mark_log_read(
                context, agent_id=page.agent_id, app_id=page.app_id, conversation_id=page.conversation_id
            )
