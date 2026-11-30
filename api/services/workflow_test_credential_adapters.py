"""Adapt saved tool configuration and workspace credential runtime for Builder tests."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol
from uuid import UUID

from clients.plugin.auth import PluginCredentialAuthClient
from clients.plugin.auth_entities import CredentialCheckResponse
from clients.plugin.errors import PluginNotImplementedError
from constants.end_user_connections import CredentialCheckStatus
from core.app.entities.app_invoke_entities import InvokeFrom
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.entities.tool_entities import ToolInvokeFrom, ToolProviderType
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.tool_manager import ToolManager
from models.provider_ids import ToolProviderID
from services.credentials.query import ToolCredentialRecord
from services.workflow.tool_credential_validation import resolve_tool_credential_root
from services.workflow_test_credentials import (
    BuilderScope,
    BuilderTestMembershipQuery,
    ResolvedTestCredential,
    TestCredentialCheck,
    TestCredentialError,
    TestCredentialRequirement,
    TestCredentialStatus,
    TestCredentialUnavailableError,
)


class BuilderTestAccessGateway:
    def __init__(
        self, *, memberships: BuilderTestMembershipQuery, rbac_enabled: bool, can_run: Callable[[BuilderScope], bool]
    ) -> None:
        self._memberships = memberships
        self._rbac_enabled = rbac_enabled
        self._can_run = can_run

    def require_access(self, scope: BuilderScope) -> None:
        membership = self._memberships.get_test_membership(scope)
        if membership is None:
            raise TestCredentialError("Builder cannot run this App.")
        if self._rbac_enabled:
            if membership.owner_id != scope.account_id and not self._can_run(scope):
                raise TestCredentialError("Builder cannot run this App.")
        elif membership.member_role not in {"owner", "admin", "editor"}:
            raise TestCredentialError("Builder cannot run this App.")


class DraftTestCredentialPlanner:
    def requirements(self, graph: Mapping[str, Any], node_id: str | None) -> tuple[TestCredentialRequirement, ...]:
        nodes = {node["id"]: node for node in graph.get("nodes", []) if node.get("type") != "custom-note"}
        selected = set(nodes) if node_id is None else {node_id}
        if node_id is not None:
            if node_id not in nodes:
                raise TestCredentialError("Test node not found.")
            if nodes[node_id]["data"].get("type") in {"iteration", "loop"}:
                # Include nested containers, but not unrelated nodes in the draft.
                while True:
                    descendants = {
                        key
                        for key, value in nodes.items()
                        if value.get("parentId") in selected
                        or value["data"].get("iteration_id") in selected
                        or value["data"].get("loop_id") in selected
                    }
                    if descendants <= selected:
                        break
                    selected |= descendants
        roots: dict[str, TestCredentialRequirement] = {}
        for key in sorted(selected):
            data = nodes[key]["data"]
            if data.get("type") != "tool" or data.get("credential_source", "workspace") == "workspace":
                continue
            try:
                root_id, root = resolve_tool_credential_root(graph, key)
            except ValueError as exc:
                raise TestCredentialError(f"Invalid test authentication configuration for node {key}.") from exc
            if root.credential_source == "workspace":
                continue
            auth = root.end_user_auth
            if auth is None or not auth.allowed_credential_types:
                raise TestCredentialError(f"Authentication methods are missing for node {root_id}.")
            previous = roots.get(root_id)
            roots[root_id] = TestCredentialRequirement(
                node_id=root_id,
                node_ids=tuple(sorted(set((previous.node_ids if previous else ()) + (key,)))),
                provider=root.provider_id,
                provider_type=root.provider_type.value,
                tool_name=root.tool_name,
                allowed_types=tuple(auth.allowed_credential_types),
                credential_id=root.test_credential_id,
            )
        return tuple(roots[key] for key in sorted(roots))


class WorkspaceTestCredentialQuery(Protocol):
    """List tool credentials visible to the admitted Builder in the active workspace."""

    def list_tools(self, *, workspace_id: str, provider: str, actor_id: str) -> Sequence[ToolCredentialRecord]:
        """Return loaded records for the named provider using the Builder's current access."""
        ...


class WorkspaceTestCredentialGateway:
    def __init__(
        self,
        *,
        queries: WorkspaceTestCredentialQuery,
        auth: PluginCredentialAuthClient,
        invoke_from: InvokeFrom = InvokeFrom.DEBUGGER,
    ) -> None:
        self._queries = queries
        self._auth = auth
        self._invoke_from = invoke_from

    def _record(self, scope: BuilderScope, requirement: TestCredentialRequirement) -> ToolCredentialRecord:
        # Never use include_credential_ids: caller-supplied references are not grants.
        provider = str(ToolProviderID(requirement.provider))
        records = self._queries.list_tools(workspace_id=scope.tenant_id, provider=provider, actor_id=scope.account_id)
        record = next((item for item in records if item.id == requirement.credential_id), None)
        if record is None:
            raise TestCredentialUnavailableError(TestCredentialStatus.DISCONNECTED)
        if record.credential_type.value not in requirement.allowed_types:
            raise TestCredentialUnavailableError(TestCredentialStatus.INCOMPATIBLE)
        return record

    def resolve(self, scope: BuilderScope, requirement: TestCredentialRequirement) -> ResolvedTestCredential:
        """Resolve an explicit actor-visible selection through workspace refresh.

        Check runtime secrets with the provider without invoking the tool. An
        unimplemented check is unsupported, as for EndUser Connections; refresh
        and other failures remain unavailable. Return secrets only after checking
        current visibility, type and credential contents again.
        """
        try:
            UUID(requirement.credential_id or "")
        except ValueError:
            raise TestCredentialUnavailableError(TestCredentialStatus.DISCONNECTED) from None
        record = self._record(scope, requirement)
        try:
            provider = ToolManager.get_builtin_provider(requirement.provider, scope.tenant_id)
            if not isinstance(provider, PluginToolProviderController):
                raise TestCredentialUnavailableError(TestCredentialStatus.INCOMPATIBLE)
            if record.credential_type not in provider.get_supported_credential_types():
                raise TestCredentialUnavailableError(TestCredentialStatus.INCOMPATIBLE)
            tool = ToolManager.get_tool_runtime(
                provider_type=ToolProviderType(requirement.provider_type),
                provider_id=requirement.provider,
                tool_name=requirement.tool_name,
                tenant_id=scope.tenant_id,
                user_id=scope.account_id,
                invoke_from=self._invoke_from,
                tool_invoke_from=ToolInvokeFrom.WORKFLOW,
                credential_id=record.id,
            )
            if tool.runtime.credential_id != record.id or tool.runtime.credential_type != record.credential_type:
                raise TestCredentialUnavailableError(TestCredentialStatus.INCOMPATIBLE)
            checked_record = self._record(scope, requirement)
            try:
                result: CredentialCheckResponse = self._auth.check_provider_credentials(
                    tenant_id=scope.tenant_id,
                    user_id=scope.account_id,
                    provider=requirement.provider,
                    credential_type=CredentialType(record.credential_type),
                    credentials=tool.runtime.credentials,
                    plugin_unique_identifier=provider.plugin_unique_identifier,
                )
            except PluginNotImplementedError:
                result = CredentialCheckResponse(
                    status=CredentialCheckStatus.UNSUPPORTED, reason_code=None, retryable=False
                )
        except TestCredentialUnavailableError:
            raise
        except Exception:
            # Legacy refresh failures do not reliably distinguish invalid grants
            # from outages. Preserve that uncertainty without invalidating rows.
            raise TestCredentialUnavailableError(TestCredentialStatus.TEMPORARILY_UNAVAILABLE) from None
        current = self._record(scope, requirement)
        if current.credential_type != record.credential_type:
            raise TestCredentialUnavailableError(TestCredentialStatus.INCOMPATIBLE)
        if current.credentials != checked_record.credentials:
            raise TestCredentialUnavailableError(TestCredentialStatus.TEMPORARILY_UNAVAILABLE)
        return ResolvedTestCredential(
            credential_id=record.id,
            credential_type=record.credential_type.value,
            credentials=dict(tool.runtime.credentials),
            check=TestCredentialCheck(status=result.status, reason_code=result.reason_code, retryable=result.retryable),
        )
