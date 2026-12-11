"""Personal agents (Claude Code, Codex, any MCP client) reading Agent Knowledge Bases over MCP.

The Origin allow-list of the MCP endpoint (the DNS-rebinding defence) holds configured origins
only. With no public URL configured it admits only loopback origins, which a rebinding page, whose
origin is its own host name, cannot present. The request's host is never added to it.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from services.authorization_server.contracts import is_loopback_url
from services.knowledge_agent.access_service import KnowledgeAgentAccessService
from services.knowledge_agent.contracts import KnowledgeAgentAuthFailure, KnowledgeAgentPrincipal
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.spaces import SQLKnowledgeAgentSpacePort
from services.knowledge_fs.feature_service import get_knowledge_fs_features


def knowledge_agent_enabled() -> bool:
    """Whether this deployment offers agent access: its own switch, and Agent Knowledge Base itself."""
    return bool(dify_config.KNOWLEDGE_AGENT_ACCESS_ENABLED) and get_knowledge_fs_features().enabled


def knowledge_agent_policy(session_maker: sessionmaker[Session]) -> KnowledgeAgentAccessPolicy:
    """The access rules over this deployment's switches and the workspace's knowledge bases."""
    return KnowledgeAgentAccessPolicy(
        session_maker=session_maker,
        spaces=SQLKnowledgeAgentSpacePort(session_maker),
        enabled=knowledge_agent_enabled,
    )


def knowledge_agent_origin_allowed(origin: str | None) -> bool:
    """Whether a request carrying this ``Origin`` may reach the MCP endpoint (DNS-rebinding defence).

    Browsers send Origin; CLI agents do not, and are admitted. A browser origin must be one of the
    configured public origins. The request's own host is never consulted: a rebinding page makes
    that host equal to its origin. A deployment with no public URL configured admits loopback
    origins only, which keeps a local setup usable from a local browser tool.
    """
    if not origin:
        return True
    configured = {_origin_of(value) for value in (dify_config.CONSOLE_WEB_URL, dify_config.SERVICE_API_URL) if value}
    if configured:
        return origin.rstrip("/") in configured
    return is_loopback_url(origin)


def _origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


__all__ = [
    "KnowledgeAgentAccessService",
    "KnowledgeAgentAuthFailure",
    "KnowledgeAgentPrincipal",
    "knowledge_agent_origin_allowed",
    "knowledge_agent_policy",
]
