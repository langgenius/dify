"""Resolve a tool's fixed credential source without falling back to workspace credentials."""

from collections.abc import Mapping
from functools import partial
from typing import TYPE_CHECKING, Any

from clients.plugin.auth import PluginCredentialAuthClient
from constants.end_user_connections import ConnectionCredentialType
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.db import session_factory
from core.plugin.entities.plugin_daemon import CredentialType
from core.plugin.impl.oauth import OAuthHandler
from core.tools.__base.tool import Tool
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.tool_entities import ToolInvokeFrom
from core.tools.tool_manager import ToolManager, WorkflowToolRuntimeSpec
from graphon.nodes.tool.exc import ToolNodeError, ToolRuntimeResolutionError
from graphon.runtime import VariablePool
from models.provider_ids import ToolProviderID
from repositories.end_user_connection_repository import EndUserConnectionRepository
from services.end_user_connection_adapters import PluginApiKeyCredentialGateway, validate_provider_authentication
from services.end_user_connection_oauth_adapters import PluginConnectionOAuthGateway
from services.end_user_connection_revision_adapters import PluginConnectionRevisions
from services.end_user_connections.entities import ToolConnectionTarget, WebConnectionContext
from services.end_user_connections.errors import (
    ConnectionConfigurationError,
    ConnectionError,
    ConnectionIdentityError,
    ConnectionRequiredError,
)
from services.end_user_connections.policy import require_owned_connection
from services.end_user_connections.revision import ConnectionRevisionAcceptance
from services.workflow.tool_credential_validation import resolve_tool_credential_root
from services.workflow_test_credentials import BuilderScope

if TYPE_CHECKING:
    from core.app.apps.workflow_app_runner import WorkflowRunDriver
    from core.tools.workflow_as_tool.tool import WorkflowTool
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever


def get_tool_runtime(
    *,
    run_context: DifyRunContext,
    knowledge_retrieval: "KnowledgeRetriever",
    workflow_id: str,
    graph: Mapping[str, Any],
    node_id: str,
    spec: WorkflowToolRuntimeSpec,
    variable_pool: VariablePool | None,
    execution_driver: "WorkflowRunDriver | None" = None,
    workflow_tool_definition: "WorkflowTool | None" = None,
) -> Tool:
    """Prepare the fixed tool runtime, deferring Guest activity until actual dispatch."""
    try:
        root_id, root = resolve_tool_credential_root(graph, node_id)
        node_data = next(
            node["data"]
            for node in graph.get("nodes", [])
            if node.get("type") != "custom-note" and node["id"] == node_id
        )
        if node_data["tool_name"] != spec.tool_name or root.provider_type.value != spec.provider_type.value:
            raise ConnectionConfigurationError()
        if spec.provider_id != root.provider_id and str(ToolProviderID(spec.provider_id)) != str(
            ToolProviderID(root.provider_id)
        ):
            raise ConnectionConfigurationError()
        if root.credential_source == "workspace":
            tool = ToolManager.get_tool_runtime(
                provider_type=spec.provider_type,
                provider_id=spec.provider_id,
                tool_name=spec.tool_name,
                tenant_id=run_context.tenant_id,
                user_id=run_context.user_id,
                invoke_from=run_context.invoke_from,
                tool_invoke_from=ToolInvokeFrom.WORKFLOW,
                credential_id=root.credential_id,
                execution_driver=execution_driver,
                knowledge_retrieval=knowledge_retrieval,
            )
        elif run_context.invoke_from == InvokeFrom.DEBUGGER and run_context.user_from == UserFrom.ACCOUNT:
            from extensions.ext_application_services import application_services

            resolved_test = application_services().workflow_test_credentials.resolve(
                BuilderScope(run_context.tenant_id, run_context.app_id, run_context.user_id),
                graph=graph,
                node_id=node_id,
            )
            provider = ToolManager.get_builtin_provider(spec.provider_id, run_context.tenant_id)
            definition = provider.get_tool(spec.tool_name)
            if definition is None:
                raise ConnectionConfigurationError()
            tool = definition.fork_tool_runtime(
                runtime=ToolRuntime(
                    tenant_id=run_context.tenant_id,
                    user_id=run_context.user_id,
                    invoke_from=run_context.invoke_from,
                    tool_invoke_from=ToolInvokeFrom.WORKFLOW,
                    credentials=dict(resolved_test.credentials),
                    credential_type=CredentialType(resolved_test.credential_type),
                    credential_id=resolved_test.credential_id,
                )
            )
        elif run_context.invoke_from == InvokeFrom.EXPLORE and run_context.user_from == UserFrom.ACCOUNT:
            from extensions.ext_application_services import application_services

            context = run_context.connection_context
            if context is None or context.workspace is None or context.workflow_id != workflow_id:
                raise ConnectionIdentityError()
            if context.tenant_id != run_context.tenant_id or context.app_id != run_context.app_id:
                raise ConnectionIdentityError()
            resolved_workspace = application_services().installed_apps.connections.resolve(
                context, account_id=run_context.user_id, node_id=node_id, graph=graph
            )
            provider = ToolManager.get_builtin_provider(spec.provider_id, run_context.tenant_id)
            definition = provider.get_tool(spec.tool_name)
            if definition is None:
                raise ConnectionConfigurationError()
            tool = definition.fork_tool_runtime(
                runtime=ToolRuntime(
                    tenant_id=run_context.tenant_id,
                    user_id=run_context.user_id,
                    invoke_from=run_context.invoke_from,
                    tool_invoke_from=ToolInvokeFrom.WORKFLOW,
                    credentials=dict(resolved_workspace.credentials),
                    credential_type=CredentialType(resolved_workspace.credential_type),
                    credential_id=resolved_workspace.credential_id,
                )
            )
        else:
            context = run_context.connection_context
            if context is None:
                # Only a caller that carries no connection context lands here: it cannot
                # choose a personal connection, so name the surface that can.
                raise ConnectionRequiredError(
                    f"Node {node_id} needs EndUser tool authorization, and this caller cannot supply a "
                    "connection. Run the app from the WebApp instead."
                )
            if (
                run_context.invoke_from != InvokeFrom.WEB_APP
                or run_context.user_from != UserFrom.END_USER
                or context.tenant_id != run_context.tenant_id
                or context.app_id != run_context.app_id
                or context.end_user_id != run_context.user_id
                or context.workflow_id != workflow_id
                or context.workspace is not None
            ):
                raise ConnectionIdentityError()
            identity = WebConnectionContext(context.tenant_id, context.app_id, context.end_user_id, context.account_id)
            repository = EndUserConnectionRepository(session_factory=session_factory.get_session_maker())
            selections = [selection for selection in context.selections if selection.node_id == root_id]
            if len(selections) != 1 or selections[0].connection_id is None:
                raise ConnectionRequiredError()
            selection = selections[0]
            connection_id = selection.connection_id
            assert connection_id is not None
            record = require_owned_connection(
                identity, repository.access_records(identity, frozenset({connection_id})).get(connection_id)
            )
            auth = PluginApiKeyCredentialGateway(auth=PluginCredentialAuthClient())
            revisions = PluginConnectionRevisions(providers=auth, snapshots=repository)
            revisions.require(identity.tenant_id, identity.app_id, graph, context.connection_revision)
            provider = auth.provider(identity.tenant_id, root.provider_id)
            canonical = str(ToolProviderID(provider.entity.identity.name))
            if selection.provider != canonical or root.end_user_auth is None:
                raise ConnectionConfigurationError()
            validate_provider_authentication(provider, root.end_user_auth)
            source = root.end_user_auth.oauth_client_source
            oauth_client = None
            if record.credential_type == ConnectionCredentialType.OAUTH2:
                gateway = PluginConnectionOAuthGateway(
                    clients=repository,
                    providers=auth,
                    handler=OAuthHandler(),
                    auth=PluginCredentialAuthClient(),
                )
                if source is None:
                    raise ConnectionConfigurationError()
                oauth_client = gateway.resolve_client(identity.tenant_id, canonical, source).snapshot
            target = ToolConnectionTarget(
                tenant_id=identity.tenant_id,
                app_id=identity.app_id,
                workflow_id=workflow_id,
                node_id=root_id,
                provider=canonical,
                allowed_credential_types=frozenset(
                    ConnectionCredentialType(value) for value in root.end_user_auth.allowed_credential_types or ()
                ),
                provider_credential_types=frozenset(
                    ConnectionCredentialType(value.value)
                    for value in provider.get_supported_credential_types()
                    if value.value in {"api-key", "oauth2"}
                ),
                oauth_client_source=source,
                oauth_client=oauth_client,
            )
            from extensions.ext_application_services import application_services

            runtime = application_services().end_user_connection_runtime
            resolved = runtime.resolve(
                identity, connection=record, target=target, connection_revision=context.connection_revision
            )
            accepted_revision = revisions.require(
                identity.tenant_id, identity.app_id, graph, context.connection_revision
            )
            repository.record_revision_acceptance(
                identity, ConnectionRevisionAcceptance.from_revisions(context.connection_revision, accepted_revision)
            )
            personal_tool = provider.get_tool(spec.tool_name).fork_tool_runtime(
                runtime=ToolRuntime(
                    tenant_id=identity.tenant_id,
                    user_id=identity.end_user_id,
                    invoke_from=run_context.invoke_from,
                    tool_invoke_from=ToolInvokeFrom.WORKFLOW,
                    credentials=dict(resolved.credentials),
                    credential_type=CredentialType(resolved.access.credential_type.value),
                    connection_id=resolved.access.id,
                )
            )
            if identity.account_id is None:
                personal_tool.before_connection_invoke = partial(runtime.record_guest_use, identity, resolved.access)
            tool = personal_tool
        return ToolManager.get_workflow_tool_runtime(
            run_context.tenant_id,
            run_context.app_id,
            node_id,
            spec,
            run_context.user_id,
            run_context.invoke_from,
            variable_pool,
            tool_runtime=tool,
            execution_driver=execution_driver,
            knowledge_retrieval=knowledge_retrieval,
            workflow_tool_definition=workflow_tool_definition,
        )
    except ConnectionError as exc:
        raise ToolRuntimeResolutionError(str(exc)) from None
    except ToolNodeError:
        raise
    except Exception:
        raise ToolRuntimeResolutionError("Could not resolve the tool connection.") from None
