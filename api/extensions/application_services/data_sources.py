"""Composition root for data-source services and shared credential gateways."""

from collections.abc import Mapping
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.datasource.datasource_manager import DatasourceManager
from core.helper.http_client_pooling import get_pooled_http_client
from core.helper.ssrf_proxy import ssrf_proxy
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.impl.oauth import OAuthHandler
from domain.website_crawl.provider import WebsiteCrawlProvider
from extensions.ext_redis import redis_client
from extensions.ext_storage import storage
from libs.datetime_utils import utc_now
from repositories.data_source.api_key_auth_repository import SQLAlchemyDataSourceApiKeyAuthBindingRepository
from repositories.data_source.credential_repository import SQLAlchemyDatasourceCredentialRepository
from repositories.data_source.oauth_binding_repository import SQLAlchemyDataSourceOAuthBindingRepository
from repositories.data_source.website_crawl_job_repository import WebsiteCrawlJobRepository
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository
from services.credentials.redis_refresh_lock import RedisCredentialRefreshLock
from services.data_source.auth.api_key_gateways import (
    ProviderApiKeyAuthCredentialValidator,
    TenantApiKeyAuthCredentialEncryptor,
)
from services.data_source.auth.api_key_service import DataSourceApiKeyAuthService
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
from services.data_source.website_crawl.contracts import (
    WebsiteCrawlCredentialReader,
    WebsiteCrawlGateway,
    WebsiteSourceReferenceQuery,
)
from services.data_source.website_crawl.crawling import WebsiteCrawlService
from services.data_source.website_crawl.gateways.credentials import DatasourceCredentialGateway
from services.data_source.website_crawl.gateways.firecrawl import FirecrawlGateway
from services.data_source.website_crawl.gateways.jina_reader import JinaReaderGateway
from services.data_source.website_crawl.gateways.watercrawl import WaterCrawlGateway
from services.data_source.website_crawl.jobs import WebsiteJobService
from services.data_source.website_crawl.retention import WebsiteCrawlRetentionService
from services.knowledge.dataset_access import DatasetAccessService


@dataclass(frozen=True, slots=True)
class DataSourceServices:
    providers: DatasourceProviderService
    website_crawl: WebsiteCrawlService
    website_jobs: WebsiteJobService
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
    providers: DatasourceProviderService
    actor: ActorAwareDatasourceCredentialGateway
    stored: TrustedStoredDatasourceCredentialGateway


def build_data_source_credentials(*, database_client: sessionmaker[Session]) -> DataSourceCredentials:
    credentials = SQLAlchemyDatasourceCredentialRepository(session_factory=database_client)
    provider_manager = PluginDatasourceManager()
    codec = PluginDatasourceCredentialCodec(provider_manager=provider_manager)
    refresher = OAuthDatasourceCredentialRefresher(
        oauth_clients=PluginDatasourceOAuthClientResolver(configs=credentials, provider_manager=provider_manager),
        oauth_handler=OAuthHandler(),
    )
    refresh_lock = RedisCredentialRefreshLock(client=redis_client)
    return DataSourceCredentials(
        providers=DatasourceProviderService(
            credentials=credentials,
            codec=codec,
            refresher=refresher,
            refresh_lock=refresh_lock,
            provider_manager=provider_manager,
        ),
        actor=ActorAwareDatasourceCredentialGateway(
            credentials=credentials, codec=codec, refresher=refresher, refresh_lock=refresh_lock
        ),
        stored=TrustedStoredDatasourceCredentialGateway(
            credentials=credentials, codec=codec, refresher=refresher, refresh_lock=refresh_lock
        ),
    )


def build_data_source_services(
    *,
    database_client: sessionmaker[Session],
    dataset_access: DatasetAccessService,
    datasets: SQLAlchemyDatasetRepository,
    documents: SQLAlchemyDocumentRepository,
    actor_credentials: ActorAwareDatasourceCredentialGateway,
    providers: DatasourceProviderService,
) -> DataSourceServices:
    oauth_bindings = SQLAlchemyDataSourceOAuthBindingRepository(session_factory=database_client)
    notion_gateway = NotionDataSourceGateway(
        client_id=dify_config.NOTION_CLIENT_ID or "",
        client_secret=dify_config.NOTION_CLIENT_SECRET or "",
        redirect_uri=dify_config.CONSOLE_API_URL + "/console/api/oauth/data-source/callback/notion",
        http_client=ssrf_proxy,
    )
    website = build_website_crawl_services(
        credentials=DatasourceCredentialGateway(datasource_credentials=providers), documents=documents
    )
    return DataSourceServices(
        providers=providers,
        website_crawl=website.crawling,
        website_jobs=website.jobs,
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
                credentials=actor_credentials, runtime_loader=DatasourceManager.get_datasource_runtime
            ),
        ),
    )


@dataclass(frozen=True, slots=True)
class WebsiteCrawlServices:
    crawling: WebsiteCrawlService
    jobs: WebsiteJobService
    retention: WebsiteCrawlRetentionService


def build_website_crawl_services(
    *,
    credentials: WebsiteCrawlCredentialReader,
    documents: WebsiteSourceReferenceQuery,
) -> WebsiteCrawlServices:
    """Wire the website crawl use cases over the provider gateways and the crawl job repository."""
    # Pooled clients avoid a new connection per request. The bounded read/connect timeouts make a stalled
    # Jina endpoint fail fast instead of pinning a worker.
    gateways: Mapping[WebsiteCrawlProvider, WebsiteCrawlGateway] = {
        WebsiteCrawlProvider.FIRECRAWL: FirecrawlGateway(http=ssrf_proxy),
        WebsiteCrawlProvider.WATERCRAWL: WaterCrawlGateway(http=ssrf_proxy),
        WebsiteCrawlProvider.JINA_READER: JinaReaderGateway(
            reader_client=get_pooled_http_client("website:jinareader", _build_jina_http_client),
            adaptive_crawl_client=get_pooled_http_client("website:adaptivecrawl", _build_jina_http_client),
        ),
    }
    job_store = _website_crawl_job_repository()
    jobs = WebsiteJobService(
        credentials=credentials,
        gateways=gateways,
        jobs=job_store,
        clock=utc_now,
    )
    retention = WebsiteCrawlRetentionService(jobs=job_store, references=documents)
    return WebsiteCrawlServices(
        crawling=WebsiteCrawlService(
            jobs=jobs, gateways=gateways, job_store=job_store, retention=retention, clock=utc_now
        ),
        jobs=jobs,
        retention=retention,
    )


def build_website_crawl_services_for_worker(*, database_client: sessionmaker[Session]) -> WebsiteCrawlServices:
    """Wire the website crawl use cases for a background worker that holds only a session factory."""
    return build_website_crawl_services(
        credentials=DatasourceCredentialGateway(
            datasource_credentials=build_data_source_credentials(database_client=database_client).providers
        ),
        documents=SQLAlchemyDocumentRepository(session_factory=database_client),
    )


def build_website_crawl_retention_for_worker(*, database_client: sessionmaker[Session]) -> WebsiteCrawlRetentionService:
    """Wire crawl record cleanup alone, for a worker that never talks to a crawl provider."""
    return WebsiteCrawlRetentionService(
        jobs=_website_crawl_job_repository(),
        references=SQLAlchemyDocumentRepository(session_factory=database_client),
    )


def _website_crawl_job_repository() -> WebsiteCrawlJobRepository:
    return WebsiteCrawlJobRepository(storage=storage, cache=redis_client)


def _build_jina_http_client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(30.0, connect=5.0),
        limits=httpx.Limits(max_keepalive_connections=50, max_connections=100),
    )
