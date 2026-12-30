"""Datasource-specific extraction input resolvers."""

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Protocol

from configs import dify_config
from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from services.data_source.credential_gateway import (
    ActorDatasourceCredentialResolver,
    NotionCredentialUnavailableError,
    StoredDatasourceCredentialResolver,
    resolve_stored_notion_access_token,
)
from services.data_source.entities.notion_import import NotionPageType
from services.data_source.website_crawl.contracts import WebsiteSourceMode
from services.data_source.website_crawl.errors import WebsiteCrawlRejectedError
from services.extraction.contracts import (
    DatasourceType,
    ExtractSetting,
    NotionInfo,
    UploadFileExtractionInput,
    WebsiteInfo,
)
from services.knowledge.entities.indexing_estimate import WebsiteJobSelection
from services.knowledge.entities.resource_scope import DocumentRef
from services.knowledge.indexing.contracts import StoredSource
from services.knowledge.indexing.errors import (
    IndexingInputSourceError,
    SourceCredentialUnavailableError,
    UnsupportedStoredSourceError,
)

if TYPE_CHECKING:
    from services.extraction.processor import WebsitePageReader

_NOTION_PROVIDER = "notion_datasource"
_NOTION_PLUGIN = "langgenius/notion_datasource"
_WEBSITE_PROVIDERS = frozenset(WebsiteCrawlProvider)
_WEBSITE_MODES = frozenset(WebsiteSourceMode)


class StoredSourceAdapter(Protocol):
    """Resolve one persisted datasource kind."""

    def resolve(self, source: StoredSource) -> ExtractSetting: ...


class KnowledgeUploadCatalog(Protocol):
    def get_by_ids(self, *, workspace_id: str, file_ids: Sequence[str]) -> Mapping[str, UploadFileExtractionInput]: ...


class WebsiteJobClaimer(Protocol):
    """Claims a crawl job a caller selected. Raises ``WebsiteCrawlError`` subtypes."""

    def resolve_job_ref(self, *, workspace_id: str, provider: WebsiteCrawlProvider, job_id: str) -> WebsiteJobRef: ...


class StoredWebsiteJobs(Protocol):
    """Rebuilds the job identity a document stored. Raises ``WebsiteCrawlRejectedError`` subtypes."""

    def stored_job_ref(
        self, *, workspace_id: str, provider: str, job_id: str, provider_instance_id: str | None
    ) -> WebsiteJobRef: ...


class FileSourceAdapter:
    def __init__(self, *, uploads: KnowledgeUploadCatalog) -> None:
        self._uploads = uploads

    def resolve(self, source: StoredSource) -> ExtractSetting:
        info = _required_info(source, "no upload file found")
        file_id = _required_string(info, "upload_file_id", "no upload file found")
        return self.resolve_selection(
            workspace_id=source.document_ref.dataset.tenant_id,
            file_id=file_id,
            document_model=source.document_model,
        )

    def resolve_selection(
        self,
        *,
        workspace_id: str,
        file_id: str,
        document_model: str,
    ) -> ExtractSetting:
        return self.resolve_selections(workspace_id=workspace_id, file_ids=(file_id,), document_model=document_model)[
            file_id
        ]

    def resolve_selections(
        self, *, workspace_id: str, file_ids: Sequence[str], document_model: str
    ) -> dict[str, ExtractSetting]:
        if not file_ids:
            return {}
        uploads = self._uploads.get_by_ids(workspace_id=workspace_id, file_ids=file_ids)
        settings: dict[str, ExtractSetting] = {}
        for file_id in file_ids:
            upload = uploads.get(file_id)
            if upload is None:
                raise IndexingInputSourceError(f"no upload file found: {file_id}")
            settings[file_id] = ExtractSetting(
                datasource_type=DatasourceType.FILE, upload_file=upload, document_model=document_model
            )
        return settings


class WebsiteSourceAdapter:
    def __init__(
        self,
        *,
        claims: WebsiteJobClaimer | None = None,
        stored_sources: StoredWebsiteJobs | None = None,
    ) -> None:
        self._claims = claims
        self._stored_sources = stored_sources

    def read_converted_page(
        self,
        ref: DocumentRef,
        *,
        load_source: Callable[[DocumentRef], StoredSource],
        website_pages: "WebsitePageReader",
    ) -> str:
        """Read a converted document's stored crawl for replay, rejecting unresolved sources and empty pages."""
        from services.extraction.processor import ExtractProcessor

        try:
            setting = self.resolve(load_source(ref))
        except IndexingInputSourceError as exc:
            raise ValueError(str(exc)) from exc
        result = ExtractProcessor.extract(setting, website_pages=website_pages)
        content = "\n".join(doc.page_content for doc in result.documents)
        if not content.strip():
            raise ValueError("Website source content is unavailable")
        return content

    def resolve(self, source: StoredSource) -> ExtractSetting:
        info = _required_info(source, "no website crawl info found")
        provider = _required_string(info, "provider")
        mode = _required_string(info, "mode")
        workspace_id = source.document_ref.dataset.tenant_id
        job_id = _website_job_id(info, provider=provider, mode=mode)
        job_ref = self._stored_job_ref(
            workspace_id=workspace_id,
            provider=provider,
            job_id=job_id,
            provider_instance_id=_string_value(info, "provider_instance_id"),
        )
        return ExtractSetting(
            datasource_type=DatasourceType.WEBSITE,
            website_info=WebsiteInfo(
                job_ref=job_ref,
                url=_required_string(info, "url"),
                mode=mode,
                only_main_content=bool(info.get("only_main_content", False)),
            ),
            document_model=source.document_model,
        )

    def resolve_selection(
        self,
        *,
        workspace_id: str,
        job: WebsiteJobSelection,
        url: str,
        mode: str,
        only_main_content: bool,
        document_model: str,
    ) -> ExtractSetting:
        _website_job_id({"job_id": job.job_id}, provider=job.provider, mode=mode)
        job_ref = self._resolve_job_ref(
            workspace_id=workspace_id,
            selection=job,
        )
        return ExtractSetting(
            datasource_type=DatasourceType.WEBSITE,
            website_info=WebsiteInfo(
                job_ref=job_ref,
                url=url,
                mode=mode,
                only_main_content=only_main_content,
            ),
            document_model=document_model,
        )

    def _resolve_job_ref(self, *, workspace_id: str, selection: WebsiteJobSelection) -> WebsiteJobRef:
        if self._claims is None:
            raise IndexingInputSourceError("website source is missing a stable provider instance")
        try:
            return self._claims.resolve_job_ref(
                workspace_id=workspace_id,
                provider=WebsiteCrawlProvider(selection.provider),
                job_id=selection.job_id,
            )
        # A provider, network or storage failure is not a missing source, so it propagates.
        except WebsiteCrawlRejectedError as error:
            raise IndexingInputSourceError(str(error)) from error

    def _stored_job_ref(
        self, *, workspace_id: str, provider: str, job_id: str, provider_instance_id: str | None
    ) -> WebsiteJobRef:
        if self._stored_sources is None:
            raise IndexingInputSourceError("website source is missing a stable provider instance")
        try:
            return self._stored_sources.stored_job_ref(
                workspace_id=workspace_id, provider=provider, job_id=job_id, provider_instance_id=provider_instance_id
            )
        except WebsiteCrawlRejectedError as error:
            # A source that recorded an instance has always reported any identity failure as this field.
            message = str(error) if provider_instance_id is None else "invalid data source field: provider_instance_id"
            raise IndexingInputSourceError(message) from error


class NotionSourceResolver:
    """Resolve actor-selected and trusted-stored Notion extraction inputs."""

    def __init__(
        self,
        *,
        actor_credentials: ActorDatasourceCredentialResolver,
        stored_credentials: StoredDatasourceCredentialResolver,
        integration_token: str | None = None,
    ) -> None:
        self._actor_credentials = actor_credentials
        self._stored_credentials = stored_credentials
        self._integration_token = integration_token

    def resolve(self, source: StoredSource) -> ExtractSetting:
        info = _required_info(source, "no notion import info found")
        document_ref = source.document_ref
        credential_id: str | None = None
        if "credential_id" in info:
            raw_credential_id = info["credential_id"]
            if not isinstance(raw_credential_id, str):
                raise SourceCredentialUnavailableError("Notion credential is unavailable")
            credential_id = raw_credential_id
        token = self._stored_token(source, credential_id)
        return self._prepared(
            tenant_id=document_ref.dataset.tenant_id,
            # The Notion plugin returns an empty workspace id for API-key credentials, and
            # extraction does not use it, so only the page id is required.
            notion_workspace_id=_string_value(info, "notion_workspace_id") or "",
            page_id=_required_string(info, "notion_page_id"),
            page_type=_notion_page_type(info),
            document_model=source.document_model,
            credential_id=credential_id,
            token=token,
        )

    def _stored_token(self, source: StoredSource, credential_id: str | None) -> str:
        document_ref = source.document_ref

        def load_token(saved_id: str) -> str:
            credentials = self._stored_credentials.resolve_for_document(
                workspace_id=document_ref.dataset.tenant_id,
                dataset_id=document_ref.dataset.dataset_id,
                document_id=document_ref.document_id,
                credential_id=saved_id,
                provider=_NOTION_PROVIDER,
                plugin_id=_NOTION_PLUGIN,
            )
            return self._required_token(credentials)

        try:
            return resolve_stored_notion_access_token(
                credential_id=credential_id,
                load_token=load_token,
                integration_token=self._integration_token or dify_config.NOTION_INTEGRATION_TOKEN,
            )
        except NotionCredentialUnavailableError as error:
            raise SourceCredentialUnavailableError("Notion credential is unavailable") from error

    def resolve_selection(
        self,
        *,
        workspace_id: str,
        actor_id: str,
        credential_id: str,
        notion_workspace_id: str,
        page_id: str,
        page_type: NotionPageType,
        document_model: str,
    ) -> ExtractSetting:
        credentials = self._actor_credentials.resolve(
            workspace_id=workspace_id,
            actor_id=actor_id,
            credential_id=credential_id,
            provider=_NOTION_PROVIDER,
            plugin_id=_NOTION_PLUGIN,
        )
        return self._prepared(
            tenant_id=workspace_id,
            notion_workspace_id=notion_workspace_id,
            page_id=page_id,
            page_type=page_type,
            document_model=document_model,
            credential_id=credential_id,
            token=self._required_token(credentials),
        )

    def _prepared(
        self,
        *,
        tenant_id: str,
        notion_workspace_id: str,
        page_id: str,
        page_type: NotionPageType,
        document_model: str,
        credential_id: str | None,
        token: str,
    ) -> ExtractSetting:
        return ExtractSetting(
            datasource_type=DatasourceType.NOTION,
            notion_info=NotionInfo(
                credential_id=credential_id,
                notion_workspace_id=notion_workspace_id,
                notion_obj_id=page_id,
                notion_page_type=page_type.value,
                tenant_id=tenant_id,
                notion_access_token=token,
            ),
            document_model=document_model,
        )

    @staticmethod
    def _required_token(credentials: Mapping[str, object]) -> str:
        token = credentials.get("integration_secret")
        if isinstance(token, str) and token:
            return token
        raise SourceCredentialUnavailableError("Notion credential is unavailable")


class CompositeStoredSourceResolver:
    """Route persisted sources to datasource-specific adapters."""

    def __init__(self, *, adapters: Mapping[str, StoredSourceAdapter]) -> None:
        self._adapters = dict(adapters)

    def resolve(self, source: StoredSource) -> ExtractSetting:
        adapter = self._adapters.get(source.source_type)
        if adapter is None:
            raise UnsupportedStoredSourceError(source.source_type)
        return adapter.resolve(source)


def _required_info(source: StoredSource, message: str) -> Mapping[str, object]:
    if source.source_info is None:
        raise IndexingInputSourceError(message)
    return source.source_info


def _string_value(info: Mapping[str, object], key: str) -> str | None:
    value = info.get(key)
    return value if isinstance(value, str) and value else None


def _required_string(info: Mapping[str, object], key: str, message: str | None = None) -> str:
    value = _string_value(info, key)
    if value is None:
        raise IndexingInputSourceError(message or f"invalid data source field: {key}")
    return value


def _website_job_id(info: Mapping[str, object], *, provider: str, mode: str) -> str:
    if provider not in _WEBSITE_PROVIDERS:
        raise IndexingInputSourceError("invalid data source field: provider")
    if mode not in _WEBSITE_MODES:
        raise IndexingInputSourceError("invalid data source field: mode")
    raw_job_id = info.get("job_id", "")
    if not isinstance(raw_job_id, str):
        raise IndexingInputSourceError("invalid data source field: job_id")
    # Crawl mode reads a job's copy of the page, so it needs the job. A provider that reads a single page
    # without creating a job, and scrape mode's fresh read, intentionally accept an empty ID.
    needs_job = (
        mode == WebsiteSourceMode.CRAWL and not WebsiteCrawlProvider(provider).traits.reads_single_page_without_job
    )
    if needs_job and not raw_job_id:
        raise IndexingInputSourceError("invalid data source field: job_id")
    return raw_job_id


def _notion_page_type(info: Mapping[str, object]) -> NotionPageType:
    value = _required_string(info, "type")
    try:
        return NotionPageType(value)
    except ValueError as error:
        raise IndexingInputSourceError("invalid data source field: type") from error
