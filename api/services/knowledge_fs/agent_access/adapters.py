"""Connections and consent kept by the knowledge-agent modules, which answer with plain JSON objects."""

from dataclasses import asdict
from typing import Protocol

from pydantic import TypeAdapter

from enums.account import TenantAccountRole
from services.authorization_server.contracts import AuthorizationUrls, ConsentSection
from services.knowledge_fs.agent_access.contracts import (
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
_CONSENT_SECTIONS = TypeAdapter(dict[ConsentSection, dict[str, object]])


class _GrantConsole(Protocol):
    def list_mine(self, *, account_id: str, tenant_id: str, urls: AuthorizationUrls) -> dict[str, object]: ...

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
        self, *, account_id: str, tenant_id: str, params: dict[str, object], urls: AuthorizationUrls
    ) -> dict[str, object]: ...

    def decide(
        self, *, account_id: str, tenant_id: str, body: dict[str, object], urls: AuthorizationUrls
    ) -> dict[str, str]: ...


class KnowledgeAgentConnections:
    def __init__(self, *, grants: _GrantConsole) -> None:
        self._grants = grants

    def list_mine(self, *, workspace_id: str, account_id: str, urls: AuthorizationUrls) -> MyConnections:
        reply = self._grants.list_mine(account_id=account_id, tenant_id=workspace_id, urls=urls)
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
        self, *, workspace_id: str, account_id: str, request: AuthorizationRequest, urls: AuthorizationUrls
    ) -> ConsentRequest:
        reply = self._server.describe(
            account_id=account_id, tenant_id=workspace_id, params=_present(request), urls=urls
        )
        sections = _CONSENT_SECTIONS.validate_python(reply["sections"])
        return _CONSENT_REQUEST.validate_python({**reply, **sections[ConsentSection.KNOWLEDGE_BASES]})

    def decide(
        self, *, workspace_id: str, account_id: str, answer: AuthorizationAnswer, urls: AuthorizationUrls
    ) -> ConsentDecision:
        body: dict[str, object] = {
            **_present(answer.request),
            "approve": answer.approve,
            "sections": {ConsentSection.KNOWLEDGE_BASES: {"knowledge_base_ids": list(answer.knowledge_base_ids)}},
        }
        reply = self._server.decide(account_id=account_id, tenant_id=workspace_id, body=body, urls=urls)
        return _CONSENT_DECISION.validate_python(reply)


def _present(request: AuthorizationRequest) -> dict[str, object]:
    """The request's parameters the agent sent, in the order the consent page receives them."""
    return {name: value for name, value in asdict(request).items() if value is not None}


def _role(role: TenantAccountRole | None) -> str | None:
    return None if role is None else role.value
