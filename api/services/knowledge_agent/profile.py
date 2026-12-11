"""The knowledge MCP endpoint as a protected resource of the authorization server."""

from __future__ import annotations

from collections.abc import Mapping
from typing import override

from pydantic import TypeAdapter

from constants.oauth_bearer import Scope
from services.authorization_server.contracts import ConsentForm, ConsentSection, Reach, ResourcePolicy, ResourceSpec
from services.authorization_server.errors import (
    AuthorizationServerError,
    ConsentNotAllowedError,
    InvalidAuthorizationRequestError,
)
from services.knowledge_agent.contracts import AUDIT_GRANT_CREATED, AUDIT_GRANT_REVOKED, KnowledgeConnections
from services.knowledge_agent.errors import (
    AgentAccessDisabledError,
    InvalidKnowledgeBasesError,
    KnowledgeAgentError,
    KnowledgeBasesBlockedError,
)
from services.knowledge_agent.oauth import TOKEN_ROW_CLIENT_ID
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy

# Where the knowledge server was first served. Saved clients still use it, and the root discovery document names it.
KNOWLEDGE_ORIGINAL_PATH = "/mcp/knowledge"

KNOWLEDGE_RESOURCE = ResourceSpec(
    path="/openapi/v1/mcp/knowledge",
    aliases=(KNOWLEDGE_ORIGINAL_PATH,),
    name="Dify Knowledge",
    scopes=(Scope.KNOWLEDGE_READ.value,),
    default_scope=Scope.KNOWLEDGE_READ.value,
    consent=ConsentForm(reaches=(Reach.WORKSPACE,), sections=(ConsentSection.KNOWLEDGE_BASES,)),
    token_row_client_id=TOKEN_ROW_CLIENT_ID,
    audit_grant_created=AUDIT_GRANT_CREATED,
    audit_grant_revoked=AUDIT_GRANT_REVOKED,
)

_LIMITS: TypeAdapter[dict[ConsentSection, list[str]]] = TypeAdapter(dict[ConsentSection, list[str]])

# What each refusal of the knowledge policy is to the authorization server at consent.
_CONSENT_REFUSALS: Mapping[type[KnowledgeAgentError], type[AuthorizationServerError]] = {
    AgentAccessDisabledError: ConsentNotAllowedError,
    InvalidKnowledgeBasesError: InvalidAuthorizationRequestError,
    KnowledgeBasesBlockedError: InvalidAuthorizationRequestError,
}


class KnowledgeAgentResourcePolicy(ResourcePolicy):
    """Consent to the knowledge endpoint: the deployment and workspace switches and the chosen knowledge bases."""

    def __init__(self, *, policy: KnowledgeAgentAccessPolicy, connections: KnowledgeConnections) -> None:
        self._policy = policy
        self._connections = connections

    @override
    def enabled(self) -> bool:
        return self._policy.deployment_enabled()

    @override
    def describe_consent(self, *, account_id: str, tenant_id: str) -> Mapping[ConsentSection, Mapping[str, object]]:
        """The workspace switch, and the blocked bases among those the member can read."""
        return {
            ConsentSection.KNOWLEDGE_BASES: {
                "agent_access_enabled": self._policy.workspace_enabled(tenant_id),
                "blocked_knowledge_base_ids": self._policy.blocked_knowledge_bases(
                    tenant_id=tenant_id, account_id=account_id
                ),
            }
        }

    @override
    def check_consent(self, *, account_id: str, tenant_id: str, section: ConsentSection, answer: object) -> object:
        """The ids of the chosen knowledge bases, the form's only section."""
        try:
            self._policy.require_workspace_enabled(tenant_id)
            chosen = answer.get("knowledge_base_ids") if isinstance(answer, Mapping) else None
            return self._policy.check_knowledge_bases(account_id=account_id, tenant_id=tenant_id, raw=chosen)
        except KnowledgeAgentError as error:
            raise _CONSENT_REFUSALS[type(error)](error.code, error.message, error.details) from error

    @override
    def on_grant_created(self, *, grant_id: str, tenant_id: str | None, limits: object) -> None:
        if tenant_id is None:
            raise ValueError("A knowledge connection belongs to one workspace")
        space_ids = _LIMITS.validate_python(limits)[ConsentSection.KNOWLEDGE_BASES]
        self._connections.add_spaces(grant_id=grant_id, tenant_id=tenant_id, space_ids=space_ids)
