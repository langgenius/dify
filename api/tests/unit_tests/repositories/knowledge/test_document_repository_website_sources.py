"""Which crawl jobs a workspace's knowledge documents still reference."""

import json
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from core.rag.index_processor.constant.index_type import IndexStructureType
from domain.website_crawl.job_ref import StoredWebsiteSource
from domain.website_crawl.provider import WebsiteCrawlProvider
from models.dataset import Document
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository

FIRECRAWL = WebsiteCrawlProvider.FIRECRAWL
INSTANCE = FIRECRAWL.instance_id()


def _document(
    document_id: str,
    *,
    tenant_id: str = "tenant-1",
    dataset_id: str = "dataset-1",
    source_type: DataSourceType = DataSourceType.WEBSITE_CRAWL,
    source_info: str | None,
) -> Document:
    row = Document(
        id=document_id,
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        position=1,
        data_source_type=source_type,
        data_source_info=source_info,
        batch="batch-1",
        name=f"Document {document_id}",
        created_from=DocumentCreatedFrom.API,
        created_by="account-1",
        indexing_status=IndexingStatus.COMPLETED,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        word_count=1,
        enabled=True,
        archived=False,
        is_paused=False,
    )
    row.created_at = datetime(2026, 1, 1)
    row.updated_at = datetime(2026, 1, 1)
    return row


def _website(
    document_id: str,
    job_id: str,
    *,
    instance: str | None = INSTANCE,
    tenant_id: str = "tenant-1",
    dataset_id: str = "dataset-1",
) -> Document:
    info: dict[str, object] = {"provider": "firecrawl", "job_id": job_id, "url": "https://example.com"}
    if instance is not None:
        info["provider_instance_id"] = instance
    return _document(document_id, tenant_id=tenant_id, dataset_id=dataset_id, source_info=json.dumps(info))


def _source(job_id: str, instance: str | None = INSTANCE) -> StoredWebsiteSource:
    return StoredWebsiteSource(provider=FIRECRAWL, job_id=job_id, provider_instance_id=instance)


def test_lists_only_the_workspaces_website_sources(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _website("doc-1", "job-1"),
                _website("doc-2", "job-2", instance=None),
                _website("doc-3", "job-other-tenant", tenant_id="tenant-2"),
                _document(
                    "doc-4",
                    source_type=DataSourceType.UPLOAD_FILE,
                    source_info=json.dumps({"provider": "firecrawl", "job_id": "job-not-a-website"}),
                ),
            ]
        )

    refs = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).list_website_source_refs("tenant-1")

    assert set(refs) == {_source("job-1"), _source("job-2", None)}


def test_scopes_to_one_dataset_or_to_every_other_dataset(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _website("doc-1", "job-1", dataset_id="dataset-1"),
                _website("doc-2", "job-2", dataset_id="dataset-2"),
                _website("doc-3", "job-3", dataset_id="dataset-3"),
                _website("doc-4", "job-other-tenant", dataset_id="dataset-2", tenant_id="tenant-2"),
            ]
        )
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)

    assert repository.list_website_source_refs("tenant-1", dataset_id="dataset-1") == (_source("job-1"),)
    assert set(repository.list_website_source_refs("tenant-1", excluding_dataset_id="dataset-1")) == {
        _source("job-2"),
        _source("job-3"),
    }


def test_skips_documents_whose_stored_source_names_no_job(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _website("doc-1", "job-1"),
                _document("doc-2", source_info=None),
                _document("doc-3", source_info=""),
                _document("doc-4", source_info="{not json"),
                _document("doc-5", source_info=json.dumps(["firecrawl", "job"])),
                _document("doc-6", source_info=json.dumps({"provider": "notion", "job_id": "job"})),
                _document("doc-7", source_info=json.dumps({"provider": "firecrawl", "job_id": "a/b"})),
            ]
        )

    refs = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).list_website_source_refs("tenant-1")

    assert refs == (_source("job-1"),)
