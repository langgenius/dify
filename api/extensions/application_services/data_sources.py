"""Composition root for data-source services and shared credential gateways."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.datasource.datasource_manager import DatasourceManager
from core.helper.ssrf_proxy import ssrf_proxy
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.impl.oauth import OAuthHandler
from extensions.ext_redis import redis_client
from libs.login import current_request_actor_id
from repositories.data_source.api_key_auth_repository import SQLAlchemyDataSourceApiKeyAuthBindingRepository
from repositories.data_source.credential_repository import SQLAlchemyDatasourceCredentialRepository
from repositories.data_source.oauth_binding_repository import SQLAlchemyDataSourceOAuthBindingRepository
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository
from services.credentials.query import CredentialQuery
from services.credentials.redis_refresh_lock import RedisCredentialRefreshLock
from services.data_source.auth.api_key_gateways import (
    ProviderApiKeyAuthCredentialValidator,
    TenantApiKeyAuthCredentialEncryptor,
)
from services.data_source.auth.api_key_service import DataSourceApiKeyAuthService
from services.data_source.auth.provider_gateway import (
    DatasourceProxyContexts,
    PluginDatasourceCatalog,
)
from services.data_source.auth.provider_service import DatasourceAuthService
from services.data_source.binding_application_service import DataSourceBindingApplicationService
from services.data_source.credential_adapters import (
    OAuthDatasourceCredentialRefresher,
    PluginDatasourceCredentialCodec,
    PluginDatasourceOAuthClientResolver,
)
from services.data_source.credential_gateway import (
    ActorAwareDatasourceCredentialGateway,
    TrustedStoredDatasourceCredentialGateway,
)
from services.data_source.notion_import_adapters import PluginNotionSourceGateway
from services.data_source.notion_import_application_service import NotionImportApplicationService
from services.data_source.notion_oauth_gateway import NotionDataSourceGateway
from services.data_source.oauth_service import DataSourceOAuthService, InvalidDataSourceOAuthProviderError
from services.data_source.provider_service import DatasourceProviderService
from services.data_source.website_service import WebsiteService
from services.knowledge.dataset_access import DatasetAccessService
from services.rag_pipeline.rag_pipeline_manage_service import RagPipelineManageService


@dataclass(frozen=True, slots=True)
class DataSourceServices:
    catalog: RagPipelineManageService
    providers: DatasourceProviderService
    auth: DatasourceAuthService
    website: WebsiteService
    api_key_auth: DataSourceApiKeyAuthService
    oauth: Mapping[str, DataSourceOAuthService]
    bindings: DataSourceBindingApplicationService
    notion_imports: NotionImportApplicationService

    def resolve_oauth(self, provider: str) -> DataSourceOAuthService:
        service = self.oauth.get(provider)
        if service is None:
            raise InvalidDataSourceOAuthProviderError("Invalid provider")
        return service


@dataclass(frozen=True, slots=True)
class DataSourceCredentials:
    store: SQLAlchemyDatasourceCredentialRepository
    plugin_manager: PluginDatasourceManager
    oauth_handler: OAuthHandler
    providers: DatasourceProviderService
    actor: ActorAwareDatasourceCredentialGateway
    stored: TrustedStoredDatasourceCredentialGateway


def build_data_source_credentials(*, database_client: sessionmaker[Session]) -> DataSourceCredentials:
    credentials = SQLAlchemyDatasourceCredentialRepository(session_factory=database_client)
    provider_manager = PluginDatasourceManager()
    codec = PluginDatasourceCredentialCodec(provider_manager=provider_manager)
    oauth_handler = OAuthHandler()
    refresher = OAuthDatasourceCredentialRefresher(
        oauth_clients=PluginDatasourceOAuthClientResolver(configs=credentials, provider_manager=provider_manager),
        oauth_handler=oauth_handler,
    )
    refresh_lock = RedisCredentialRefreshLock(client=redis_client)
    actor = ActorAwareDatasourceCredentialGateway(
        credentials=credentials, codec=codec, refresher=refresher, refresh_lock=refresh_lock
    )
    return DataSourceCredentials(
        store=credentials,
        plugin_manager=provider_manager,
        oauth_handler=oauth_handler,
        providers=DatasourceProviderService(
            actor_credentials=actor,
            credentials=credentials,
            codec=codec,
            refresher=refresher,
            refresh_lock=refresh_lock,
            provider_manager=provider_manager,
            request_actor_id=current_request_actor_id,
        ),
        actor=actor,
        stored=TrustedStoredDatasourceCredentialGateway(
            credentials=credentials, codec=codec, refresher=refresher, refresh_lock=refresh_lock
        ),
    )


def build_data_source_services(
    *,
    database_client: sessionmaker[Session],
    can_authorize_credentials: Callable[[str, str, str | None], bool],
    dataset_access: DatasetAccessService,
    datasets: SQLAlchemyDatasetRepository,
    documents: SQLAlchemyDocumentRepository,
    credentials: DataSourceCredentials,
    queries: CredentialQuery,
) -> DataSourceServices:
    oauth_bindings = SQLAlchemyDataSourceOAuthBindingRepository(session_factory=database_client)
    notion_gateway = NotionDataSourceGateway(
        client_id=dify_config.NOTION_CLIENT_ID or "",
        client_secret=dify_config.NOTION_CLIENT_SECRET or "",
        redirect_uri=dify_config.CONSOLE_API_URL + "/console/api/oauth/data-source/callback/notion",
        http_client=ssrf_proxy,
    )
    return DataSourceServices(
        catalog=RagPipelineManageService(
            credentials.plugin_manager.fetch_datasource_providers, credentials.store.authorized_provider_keys
        ),
        providers=credentials.providers,
        auth=DatasourceAuthService(
            store=credentials.store,
            plugins=PluginDatasourceCatalog(
                credentials.plugin_manager, credentials.oauth_handler, console_api_url=dify_config.CONSOLE_API_URL
            ),
            queries=queries,
            contexts=DatasourceProxyContexts(),
            can_authorize_credentials=can_authorize_credentials,
        ),
        website=WebsiteService(
            providers=credentials.providers,
        ),
        api_key_auth=DataSourceApiKeyAuthService(
            bindings=SQLAlchemyDataSourceApiKeyAuthBindingRepository(session_factory=database_client),
            validator=ProviderApiKeyAuthCredentialValidator(),
            encryptor=TenantApiKeyAuthCredentialEncryptor(),
        ),
        oauth={
            "notion": DataSourceOAuthService(
                provider_name="notion",
                provider_gateway=notion_gateway,
                bindings=oauth_bindings,
                is_internal_provider=dify_config.NOTION_INTEGRATION_TYPE == "internal",
                internal_access_token=dify_config.NOTION_INTERNAL_SECRET,
            )
        },
        bindings=DataSourceBindingApplicationService(bindings=oauth_bindings),
        notion_imports=NotionImportApplicationService(
            dataset_access=dataset_access,
            datasets=datasets,
            documents=documents,
            source=PluginNotionSourceGateway(
                credentials=credentials.actor, runtime_loader=DatasourceManager.get_datasource_runtime
            ),
        ),
    )


def build_website_service(*, database_client: sessionmaker[Session]) -> WebsiteService:
    return WebsiteService(
        providers=build_data_source_credentials(database_client=database_client).providers,
    )
