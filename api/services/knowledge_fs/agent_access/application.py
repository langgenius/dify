from enums.account import TenantAccountRole
from machinery.context import RequestContext
from services.knowledge_fs.agent_access.contracts import (
    AgentConnections,
    AgentConsent,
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


class AgentAccessService:
    def __init__(self, *, connections: AgentConnections, consent: AgentConsent) -> None:
        self._connections = connections
        self._consent = consent

    def list_mine(self, *, context: RequestContext, urls: AgentUrls) -> MyConnections:
        return self._connections.list_mine(
            workspace_id=context.active_workspace_id, account_id=context.account_id, urls=urls
        )

    def create_personal_token(self, *, context: RequestContext, request: PersonalTokenRequest) -> PersonalToken:
        return self._connections.create_personal_token(
            workspace_id=context.active_workspace_id, account_id=context.account_id, request=request
        )

    def update_grant(self, *, context: RequestContext, grant_id: str, knowledge_base_ids: tuple[str, ...]) -> Grant:
        return self._connections.update_grant(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            grant_id=grant_id,
            knowledge_base_ids=knowledge_base_ids,
        )

    def revoke_grant(self, *, context: RequestContext, role: TenantAccountRole | None, grant_id: str) -> None:
        self._connections.revoke_grant(
            workspace_id=context.active_workspace_id, account_id=context.account_id, role=role, grant_id=grant_id
        )

    def workspace_settings(self, *, context: RequestContext, role: TenantAccountRole | None) -> WorkspaceConnections:
        return self._connections.workspace_settings(workspace_id=context.active_workspace_id, role=role)

    def update_workspace_settings(
        self, *, context: RequestContext, role: TenantAccountRole | None, enabled: bool
    ) -> WorkspaceConnections:
        return self._connections.update_workspace_settings(
            workspace_id=context.active_workspace_id, account_id=context.account_id, role=role, enabled=enabled
        )

    def describe_authorization(
        self, *, context: RequestContext, request: AuthorizationRequest, urls: AgentUrls
    ) -> ConsentRequest:
        return self._consent.describe(
            workspace_id=context.active_workspace_id, account_id=context.account_id, request=request, urls=urls
        )

    def decide_authorization(
        self, *, context: RequestContext, answer: AuthorizationAnswer, urls: AgentUrls
    ) -> ConsentDecision:
        return self._consent.decide(
            workspace_id=context.active_workspace_id, account_id=context.account_id, answer=answer, urls=urls
        )
