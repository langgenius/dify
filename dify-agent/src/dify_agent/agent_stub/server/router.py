"""Embeddable router factory for Dify Agent stub endpoints.

The standalone stub server, the external run server (direct/auto modes), and the
in-process reverse-tunnel ASGI sub-app all mount this same router so the Agent
Stub protocol, principal resolution, and file/config/knowledge control-plane
behavior stay identical regardless of hosting mode.

Security contract:
- External HTTP mounts supply a non-None ``token_codec`` to authenticate
  ``Authorization: Bearer <JWE>`` headers.
- Embedded in-process reverse-tunnel sub-apps pass ``token_codec=None`` and must
  never be exposed on an external TCP listener; they accept only the trusted
  ``AgentStubPrincipal`` injected into the private ASGI scope key by
  ``AgentStubTunnelClient``, rejecting any unauthenticated HTTP call with 503.

The factory is intentionally settings-agnostic: callers must pass already
constructed token-codec and request-handler dependencies rather than having this
module read environment variables or import server settings directly.
"""

from __future__ import annotations

from fastapi import APIRouter

from dify_agent.agent_stub.server.agent_stub_config import AgentStubConfigRequestHandler
from dify_agent.agent_stub.server.agent_stub_files import AgentStubFileRequestHandler
from dify_agent.agent_stub.server.routes.agent_stub import create_agent_stub_http_router
from dify_agent.agent_stub.server.tokens.agent_stub import AgentStubTokenCodec
from dify_agent.agent_stub.server.knowledge import AgentStubKnowledgeHandler


def create_agent_stub_router(
    *,
    token_codec: AgentStubTokenCodec | None,
    file_request_handler: AgentStubFileRequestHandler | None = None,
    config_request_handler: AgentStubConfigRequestHandler | None = None,
    knowledge_request_handler: AgentStubKnowledgeHandler | None = None,
) -> APIRouter:
    """Build the embeddable stub router from pre-built server dependencies."""
    return create_agent_stub_http_router(
        token_codec,
        file_request_handler,
        config_request_handler,
        knowledge_request_handler,
    )


__all__ = ["create_agent_stub_router"]
