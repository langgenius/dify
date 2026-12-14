"""The knowledge MCP endpoint as a protected resource of the authorization server."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import override

from pydantic import JsonValue, TypeAdapter
from sqlalchemy.orm import Session

from models.knowledge_agent import KnowledgeAgentGrantSpace
from models.oauth import OAuthGrant
from services.authorization_server.profile import ResourcePolicy, ResourceSpec
from services.knowledge_agent.contracts import AUDIT_GRANT_CREATED, AUDIT_GRANT_REVOKED
from services.knowledge_agent.oauth import (
    ACCESS_TOKEN_PREFIX,
    DEFAULT_KNOWLEDGE_AGENT_SCOPE,
    KNOWLEDGE_AGENT_SCOPES,
    REFRESH_TOKEN_PREFIX,
    RESOURCE_PATH,
    TOKEN_ROW_CLIENT_ID,
)
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy

KNOWLEDGE_RESOURCE = ResourceSpec(
    path=RESOURCE_PATH,
    name="Dify Agent Knowledge Base",
    scopes=KNOWLEDGE_AGENT_SCOPES,
    default_scope=DEFAULT_KNOWLEDGE_AGENT_SCOPE,
    access_token_prefix=ACCESS_TOKEN_PREFIX,
    refresh_token_prefix=REFRESH_TOKEN_PREFIX,
    token_row_client_id=TOKEN_ROW_CLIENT_ID,
    audit_grant_created=AUDIT_GRANT_CREATED,
    audit_grant_revoked=AUDIT_GRANT_REVOKED,
)

_SPACE_IDS: TypeAdapter[list[str]] = TypeAdapter(list[str])


def add_grant_spaces(session: Session, grant: OAuthGrant, space_ids: Iterable[str]) -> None:
    """Add the knowledge bases chosen for a connection, in the caller's transaction."""
    session.add_all(
        KnowledgeAgentGrantSpace(grant_id=grant.id, control_space_id=space_id, tenant_id=grant.tenant_id)
        for space_id in space_ids
    )


class KnowledgeAgentResourcePolicy(ResourcePolicy):
    """Consent to the knowledge endpoint: the deployment and workspace switches and the chosen knowledge bases."""

    def __init__(self, policy: KnowledgeAgentAccessPolicy) -> None:
        self._policy = policy

    @override
    def enabled(self) -> bool:
        return self._policy.deployment_enabled()

    @override
    def describe_consent(self, *, account_id: str, tenant_id: str) -> Mapping[str, object]:
        """The workspace switch, and the blocked bases among those the member can read."""
        return {
            "agent_access_enabled": self._policy.workspace_enabled(tenant_id),
            "blocked_knowledge_base_ids": self._policy.blocked_knowledge_bases(
                tenant_id=tenant_id, account_id=account_id
            ),
        }

    @override
    def check_consent(self, *, account_id: str, tenant_id: str, body: Mapping[str, object]) -> JsonValue:
        """The ids of the chosen knowledge bases."""
        self._policy.require_workspace_enabled(tenant_id)
        return [
            *self._policy.check_knowledge_bases(
                account_id=account_id, tenant_id=tenant_id, raw=body.get("knowledge_base_ids")
            )
        ]

    @override
    def on_grant_created(self, session: Session, grant: OAuthGrant, limits: JsonValue) -> None:
        add_grant_spaces(session, grant, _SPACE_IDS.validate_python(limits))
