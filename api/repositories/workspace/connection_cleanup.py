"""Remove workspace-owned connection records during workspace deletion."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.helper.provider_cache import SingletonProviderCredentialsCache, ToolProviderCredentialsCache
from core.tools.entities.tool_entities import ToolProviderType
from models.api_based_extension import APIBasedExtension
from models.credential_permission import CredentialPermission, CredentialType
from models.dataset import ExternalKnowledgeApis, ExternalKnowledgeBindings
from models.oauth import DatasourceOauthTenantParamConfig, DatasourceProvider
from models.source import DataSourceApiKeyAuthBinding, DataSourceOauthBinding
from models.tools import ApiToolProvider, BuiltinToolProvider, MCPToolProvider, ToolLabelBinding, ToolOAuthTenantClient


def delete_workspace_connections(session: Session, tenant_id: str) -> None:
    """Remove local connection settings and credentials for the workspace being deleted.

    The caller owns the transaction. Evict credential caches before committing so
    a failed eviction leaves the database identifiers available for a retry.
    """
    for name in session.scalars(select(ApiToolProvider.name).where(ApiToolProvider.tenant_id == tenant_id)):
        SingletonProviderCredentialsCache(tenant_id, ToolProviderType.API.value, name).delete()
    for provider, credential_id in session.execute(
        select(BuiltinToolProvider.provider, BuiltinToolProvider.id).where(BuiltinToolProvider.tenant_id == tenant_id)
    ):
        ToolProviderCredentialsCache(tenant_id, provider, credential_id).delete()

    for tool_type, provider_model in ((ToolProviderType.API, ApiToolProvider), (ToolProviderType.MCP, MCPToolProvider)):
        session.execute(
            delete(ToolLabelBinding).where(
                ToolLabelBinding.tool_type == tool_type,
                ToolLabelBinding.tool_id.in_(select(provider_model.id).where(provider_model.tenant_id == tenant_id)),
            )
        )
    session.execute(
        delete(CredentialPermission).where(
            CredentialPermission.tenant_id == tenant_id,
            CredentialPermission.credential_type.in_(
                (CredentialType.BUILTIN_TOOL_PROVIDER, CredentialType.DATASOURCE_PROVIDER)
            ),
        )
    )
    for model in (
        ApiToolProvider,
        MCPToolProvider,
        BuiltinToolProvider,
        ToolOAuthTenantClient,
        DatasourceProvider,
        DatasourceOauthTenantParamConfig,
        DataSourceApiKeyAuthBinding,
        DataSourceOauthBinding,
        ExternalKnowledgeBindings,
        ExternalKnowledgeApis,
        APIBasedExtension,
    ):
        session.execute(delete(model).where(model.tenant_id == tenant_id))
