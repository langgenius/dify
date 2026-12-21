"""Refusals because a workspace or a knowledge base has agent access turned off."""

from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus

from services.authorization_server.contracts import AccessError


class AgentAccessDisabledError(AccessError):
    """The workspace's admins turned agent access off."""

    def __init__(self) -> None:
        super().__init__(HTTPStatus.FORBIDDEN, "agent_access_disabled", "Agent access is turned off for this workspace")


class KnowledgeBasesBlockedError(AccessError):
    """Some chosen knowledge bases have agent access turned off; ``details`` names them."""

    def __init__(self, details: Mapping[str, object]) -> None:
        super().__init__(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "knowledge_base_agent_access_blocked",
            "Agent access is turned off for some knowledge bases",
            dict(details),
        )
