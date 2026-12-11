"""Refusals of the knowledge-agent services, without protocol status; each transport maps them to its answers."""

from __future__ import annotations

from collections.abc import Mapping

from services.authorization_server.errors import CONNECTIONS_UNAVAILABLE


class KnowledgeAgentError(Exception):
    """A client-visible refusal: a stable ``code``, a ``message`` for people and optional ``details``."""

    def __init__(self, code: str, message: str, details: Mapping[str, object] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details: Mapping[str, object] = details or {}


class AgentAccessUnavailableError(KnowledgeAgentError):
    """The deployment does not offer agent connections."""

    def __init__(self) -> None:
        super().__init__("agent_access_unavailable", CONNECTIONS_UNAVAILABLE)


class AgentAccessDisabledError(KnowledgeAgentError):
    """The workspace's admins turned agent access off."""

    def __init__(self) -> None:
        super().__init__("agent_access_disabled", "Agent access is turned off for this workspace")


class InvalidBearerError(KnowledgeAgentError):
    """The bearer does not stand for a live connection of an active member."""

    def __init__(self) -> None:
        super().__init__("invalid_token", "The access token is invalid or expired")


class InvalidKnowledgeBasesError(KnowledgeAgentError):
    """The chosen knowledge bases are malformed or not all readable; ``details`` may name the rejected ids."""

    def __init__(self, message: str, details: Mapping[str, object] | None = None) -> None:
        super().__init__("invalid_knowledge_bases", message, details)


class KnowledgeBasesBlockedError(KnowledgeAgentError):
    """Some chosen knowledge bases have agent access turned off; ``details`` names them."""

    def __init__(self, details: Mapping[str, object]) -> None:
        super().__init__(
            "knowledge_base_agent_access_blocked", "Agent access is turned off for some knowledge bases", details
        )


class GrantNotFoundError(KnowledgeAgentError):
    """No live connection with that id in the workspace."""

    def __init__(self) -> None:
        super().__init__("agent_grant_not_found", "Connection not found")


class ConnectionPermissionDeniedError(KnowledgeAgentError):
    """The member may not do this to the connection or the workspace."""

    def __init__(self, message: str) -> None:
        super().__init__("permission_denied", message)


class InvalidTokenNameError(KnowledgeAgentError):
    def __init__(self, message: str) -> None:
        super().__init__("invalid_name", message)


class InvalidTokenExpiryError(KnowledgeAgentError):
    def __init__(self, message: str) -> None:
        super().__init__("invalid_expiry", message)
