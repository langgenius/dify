"""Composition root for data-source services and shared credential gateways."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.datasource.datasource_manager import DatasourceManager
from core.helper.http_client_pooling import get_pooled_http_client
from core.helper.ssrf_proxy import ssrf_proxy
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.impl.oauth import OAuthHandler
from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from extensions.ext_redis import redis_client
from extensions.ext_storage import storage
from libs.datetime_utils import utc_now
from libs.login import current_request_actor_id
from repositories.data_source.api_key_auth_repository import SQLAlchemyDataSourceApiKeyAuthBindingRepository
from repositories.data_source.credential_repository import SQLAlchemyDatasourceCredentialRepository
from repositories.data_source.oauth_binding_repository import SQLAlchemyDataSourceOAuthBindingRepository
from repositories.data_source.website_crawl_job_repository import WebsiteCrawlJobRepository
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
from services.data_source.website_crawl.access import WebsiteProviderAccess
from services.data_source.website_crawl.claiming import WebsiteJobClaimService
from services.data_source.website_crawl.contracts import (
    JinaReader,
    WebsiteCrawlCredentialReader,
    WebsiteCrawlGateway,
    WebsiteJobPageReader,
    WebsiteJobVerifier,
    WebsiteSourceReferenceQuery,
)
from services.data_source.website_crawl.crawling import WebsiteCrawlService
from services.data_source.website_crawl.gateways.credentials import DatasourceCredentialGateway
from services.data_source.website_crawl.gateways.firecrawl import FirecrawlGateway
from services.data_source.website_crawl.gateways.jina_reader import JinaReaderGateway
from services.data_source.website_crawl.gateways.watercrawl import WaterCrawlGateway
from services.data_source.website_crawl.jina_crawl import JinaCrawlWorker
from services.data_source.website_crawl.pages import WebsitePageService
from services.data_source.website_crawl.retention import WebsiteCrawlRetentionService
from services.data_source.website_crawl.stored_sources import WebsiteStoredSourceService
from services.knowledge.dataset_access import DatasetAccessService


@dataclass(frozen=True, slots=True)
class DataSourceServices:
    providers: DatasourceProviderService
    credentials: ActorAwareDatasourceCredentialGateway
    auth: DatasourceAuthService
    website_crawl: WebsiteCrawlService
    website_sources: "WebsiteSourceServices"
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

    def requires_credentials(workspace_id: str, provider: str, plugin_id: str) -> bool:
        declaration = provider_manager.fetch_datasource_provider(workspace_id, f"{plugin_id}/{provider}").declaration
        return bool(declaration.credentials_schema or declaration.oauth_schema)

    return DataSourceCredentials(
        store=credentials,
        plugin_manager=provider_manager,
        oauth_handler=oauth_handler,
        providers=DatasourceProviderService(
            credentials=credentials,
            codec=codec,
            refresher=refresher,
            refresh_lock=refresh_lock,
            provider_manager=provider_manager,
            request_actor_id=current_request_actor_id,
        ),
        actor=ActorAwareDatasourceCredentialGateway(
            requires_credentials=requires_credentials,
            credentials=credentials,
            codec=codec,
            refresher=refresher,
            refresh_lock=refresh_lock,
        ),
        stored=TrustedStoredDatasourceCredentialGateway(
            credentials=credentials, codec=codec, refresher=refresher, refresh_lock=refresh_lock
        ),
    )


def build_data_source_services(
    *,
    database_client: sessionmaker[Session],
    can_authorize_credentials: Callable[[str, str], bool],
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
    website = build_website_crawl_services(
        credentials=DatasourceCredentialGateway(datasource_credentials=credentials.providers), documents=documents
    )
    return DataSourceServices(
        credentials=credentials.actor,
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
        website_crawl=website.crawling,
        website_sources=website.sources,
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


@dataclass(frozen=True, slots=True)
class WebsiteSourceServices:
    """The crawl use cases knowledge documents are built on."""

    claims: WebsiteJobClaimService
    stored_sources: WebsiteStoredSourceService
    pages: WebsitePageService


@dataclass(frozen=True, slots=True)
class WebsiteCrawlServices:
    crawling: WebsiteCrawlService
    sources: WebsiteSourceServices


@dataclass(frozen=True, slots=True)
class _WebsiteGateways:
    """The provider gateways, grouped by what each provider offers."""

    crawl: Mapping[WebsiteCrawlProvider, WebsiteCrawlGateway]
    jina: JinaReader
    job_pages: Mapping[WebsiteCrawlProvider, WebsiteJobPageReader]
    verifiers: Mapping[WebsiteCrawlProvider, WebsiteJobVerifier]


def build_website_crawl_services(
    *,
    credentials: WebsiteCrawlCredentialReader,
    documents: WebsiteSourceReferenceQuery,
) -> WebsiteCrawlServices:
    """Wire the website crawl use cases over the provider gateways and the crawl job repository."""
    gateways = _website_gateways()
    job_store = _website_crawl_job_repository()
    access = WebsiteProviderAccess(credentials=credentials)
    claims = WebsiteJobClaimService(access=access, verifiers=gateways.verifiers, jobs=job_store, clock=utc_now)
    return WebsiteCrawlServices(
        crawling=WebsiteCrawlService(
            access=access,
            claims=claims,
            gateways=gateways.crawl,
            jina=gateways.jina,
            enqueue_jina=_enqueue_jina_crawl,
            job_store=job_store,
            retention=WebsiteCrawlRetentionService(jobs=job_store, references=documents),
            clock=utc_now,
        ),
        sources=WebsiteSourceServices(
            claims=claims,
            stored_sources=WebsiteStoredSourceService(access=access),
            pages=WebsitePageService(
                access=access,
                gateways=gateways.crawl,
                jina=gateways.jina,
                job_page_readers=gateways.job_pages,
                jobs=job_store,
            ),
        ),
    )


def build_website_stored_sources_for_worker(*, database_client: sessionmaker[Session]) -> WebsiteStoredSourceService:
    """Wire stored-source validation alone, for a worker that never talks to a crawl provider."""
    return WebsiteStoredSourceService(access=_website_access_for_worker(database_client))


def build_website_pages_for_worker(*, database_client: sessionmaker[Session]) -> WebsitePageService:
    """Wire page reading for an indexing worker that holds only a session factory."""
    gateways = _website_gateways()
    return WebsitePageService(
        access=_website_access_for_worker(database_client),
        gateways=gateways.crawl,
        jina=gateways.jina,
        job_page_readers=gateways.job_pages,
        jobs=_website_crawl_job_repository(),
    )


def build_jina_crawl_for_worker(*, database_client: sessionmaker[Session]) -> JinaCrawlWorker:
    """Wire the Jina background worker over the scoped job store and current workspace credentials."""
    return JinaCrawlWorker(
        access=_website_access_for_worker(database_client),
        reader=_jina_reader_gateway(),
        jobs=_website_crawl_job_repository(),
        clock=utc_now,
    )


def build_website_crawl_retention_for_worker(*, database_client: sessionmaker[Session]) -> WebsiteCrawlRetentionService:
    """Wire crawl record cleanup alone, for a worker that never talks to a crawl provider."""
    return WebsiteCrawlRetentionService(
        jobs=_website_crawl_job_repository(),
        references=SQLAlchemyDocumentRepository(session_factory=database_client),
    )


def _website_access_for_worker(database_client: sessionmaker[Session]) -> WebsiteProviderAccess:
    return WebsiteProviderAccess(
        credentials=DatasourceCredentialGateway(
            datasource_credentials=build_data_source_credentials(database_client=database_client).providers
        )
    )


def _website_gateways() -> _WebsiteGateways:
    firecrawl = FirecrawlGateway(http=ssrf_proxy)
    watercrawl = WaterCrawlGateway(http=ssrf_proxy)
    return _WebsiteGateways(
        crawl={
            WebsiteCrawlProvider.FIRECRAWL: firecrawl,
            WebsiteCrawlProvider.WATERCRAWL: watercrawl,
        },
        jina=_jina_reader_gateway(),
        job_pages={WebsiteCrawlProvider.WATERCRAWL: watercrawl},
        verifiers={WebsiteCrawlProvider.FIRECRAWL: firecrawl, WebsiteCrawlProvider.WATERCRAWL: watercrawl},
    )


def _jina_reader_gateway() -> JinaReaderGateway:
    """Use the pooled client for single reads and the SSRF-safe owner for multi-page reads."""
    return JinaReaderGateway(
        reader_client=get_pooled_http_client("website:jinareader", _build_jina_http_client),
        http=ssrf_proxy,
        clock=utc_now,
    )


def _enqueue_jina_crawl(ref: WebsiteJobRef, url: str, limit: int, expires: float) -> None:
    """Dispatch the already-recorded job, never placing provider credentials in its task payload."""
    from tasks.jina_website_crawl_task import jina_website_crawl_task

    jina_website_crawl_task.apply_async(args=(ref.workspace_id, ref.job_id, url, limit), expires=expires)


def _website_crawl_job_repository() -> WebsiteCrawlJobRepository:
    return WebsiteCrawlJobRepository(storage=storage, cache=redis_client)


def _build_jina_http_client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(30.0, connect=5.0),
        limits=httpx.Limits(max_keepalive_connections=50, max_connections=100),
    )
