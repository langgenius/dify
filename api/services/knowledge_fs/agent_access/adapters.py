"""Connections and consent kept by the knowledge-agent modules, which answer with plain JSON objects."""

from dataclasses import asdict
from typing import Protocol

from pydantic import TypeAdapter

from enums.account import TenantAccountRole
from services.knowledge_agent.contracts import KnowledgeAgentUrls
from services.knowledge_fs.agent_access.contracts import (
    AgentUrls,
    AuthorizationAnswer,
    AuthorizationRequest,
    ConsentDecision,
    ConsentRequest,
    Grant,
    MyConnections,
    PersonalToken,
    PersonalTokenRequest,
    WorkspaceConnections,
)

_MY_CONNECTIONS = TypeAdapter(MyConnections)
_WORKSPACE_CONNECTIONS = TypeAdapter(WorkspaceConnections)
_PERSONAL_TOKEN = TypeAdapter(PersonalToken)
_GRANT = TypeAdapter(Grant)
_CONSENT_REQUEST = TypeAdapter(ConsentRequest)
_CONSENT_DECISION = TypeAdapter(ConsentDecision)


class _GrantConsole(Protocol):
    def list_mine(self, *, account_id: str, tenant_id: str, urls: KnowledgeAgentUrls) -> dict[str, object]: ...

    def create_personal_token(
        self, *, account_id: str, tenant_id: str, body: dict[str, object]
    ) -> dict[str, object]: ...

    def update_grant(
        self, *, account_id: str, tenant_id: str, grant_id: str, body: dict[str, object]
    ) -> dict[str, object]: ...

    def revoke_grant(self, *, account_id: str, tenant_id: str, role: str | None, grant_id: str) -> None: ...

    def workspace_settings(self, *, tenant_id: str, role: str | None) -> dict[str, object]: ...

    def update_workspace_settings(
        self, *, account_id: str, tenant_id: str, role: str | None, body: dict[str, object]
    ) -> dict[str, object]: ...


class _AuthorizationServer(Protocol):
    def describe(
        self, *, account_id: str, tenant_id: str, params: dict[str, object], urls: KnowledgeAgentUrls
    ) -> dict[str, object]: ...

    def decide(
        self, *, account_id: str, tenant_id: str, body: dict[str, object], urls: KnowledgeAgentUrls
    ) -> dict[str, str]: ...


class KnowledgeAgentConnections:
    def __init__(self, *, grants: _GrantConsole) -> None:
        self._grants = grants

    def list_mine(self, *, workspace_id: str, account_id: str, urls: AgentUrls) -> MyConnections:
        reply = self._grants.list_mine(account_id=account_id, tenant_id=workspace_id, urls=_urls(urls))
        return _MY_CONNECTIONS.validate_python(reply)

    def create_personal_token(
        self, *, workspace_id: str, account_id: str, request: PersonalTokenRequest
    ) -> PersonalToken:
        reply = self._grants.create_personal_token(
            account_id=account_id,
            tenant_id=workspace_id,
            body={
                "name": request.name,
                "knowledge_base_ids": list(request.knowledge_base_ids),
                "expires_in_days": request.expires_in_days,
            },
        )
        return _PERSONAL_TOKEN.validate_python(reply)

    def update_grant(
        self, *, workspace_id: str, account_id: str, grant_id: str, knowledge_base_ids: tuple[str, ...]
    ) -> Grant:
        reply = self._grants.update_grant(
            account_id=account_id,
            tenant_id=workspace_id,
            grant_id=grant_id,
            body={"knowledge_base_ids": list(knowledge_base_ids)},
        )
        return _GRANT.validate_python(reply)

    def revoke_grant(
        self, *, workspace_id: str, account_id: str, role: TenantAccountRole | None, grant_id: str
    ) -> None:
        self._grants.revoke_grant(account_id=account_id, tenant_id=workspace_id, role=_role(role), grant_id=grant_id)

    def workspace_settings(self, *, workspace_id: str, role: TenantAccountRole | None) -> WorkspaceConnections:
        return _WORKSPACE_CONNECTIONS.validate_python(
            self._grants.workspace_settings(tenant_id=workspace_id, role=_role(role))
        )

    def update_workspace_settings(
        self, *, workspace_id: str, account_id: str, role: TenantAccountRole | None, enabled: bool
    ) -> WorkspaceConnections:
        reply = self._grants.update_workspace_settings(
            account_id=account_id, tenant_id=workspace_id, role=_role(role), body={"enabled": enabled}
        )
        return _WORKSPACE_CONNECTIONS.validate_python(reply)


class KnowledgeAgentConsent:
    def __init__(self, *, server: _AuthorizationServer) -> None:
        self._server = server

    def describe(
        self, *, workspace_id: str, account_id: str, request: AuthorizationRequest, urls: AgentUrls
    ) -> ConsentRequest:
        reply = self._server.describe(
            account_id=account_id, tenant_id=workspace_id, params=_present(request), urls=_urls(urls)
        )
        return _CONSENT_REQUEST.validate_python(reply)

    def decide(
        self, *, workspace_id: str, account_id: str, answer: AuthorizationAnswer, urls: AgentUrls
    ) -> ConsentDecision:
        body: dict[str, object] = {
            **_present(answer.request),
            "approve": answer.approve,
            "knowledge_base_ids": list(answer.knowledge_base_ids),
        }
        reply = self._server.decide(account_id=account_id, tenant_id=workspace_id, body=body, urls=_urls(urls))
        return _CONSENT_DECISION.validate_python(reply)


def _present(request: AuthorizationRequest) -> dict[str, object]:
    """The request's parameters the agent sent, in the order the consent page receives them."""
    return {name: value for name, value in asdict(request).items() if value is not None}


def _role(role: TenantAccountRole | None) -> str | None:
    return None if role is None else role.value


def _urls(urls: AgentUrls) -> KnowledgeAgentUrls:
    return KnowledgeAgentUrls(
        issuer=urls.issuer,
        resource=urls.resource,
        authorize=urls.authorize,
        token=urls.token,
        register=urls.register,
        revocation=urls.revocation,
    )
