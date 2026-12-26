from dataclasses import replace
from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from models.dataset import Dataset, DatasetCollectionBinding, DatasetProcessRule, Document, DocumentSegment
from models.enums import IndexingStatus, ProcessRuleMode, SegmentStatus
from models.source import DataSourceOauthBinding
from repositories.knowledge.documents.creation import build_dataset_for_documents, save_prepared_documents
from services.knowledge.documents.contracts import (
    DocumentIndexingJobs,
    DocumentPersistenceNotFoundError,
    DocumentSourceFileNotFoundError,
    DocumentWriteConfig,
    DocumentWriteNotionPage,
    DocumentWriteNotionSource,
    DocumentWriteProcessRule,
    DocumentWriteSource,
    DocumentWriteWebsiteSource,
)
from services.knowledge.entities.resource_scope import DatasetRef
from tests.helpers.unit.model_factories import make_account, make_dataset, make_document, make_tenant, make_upload_file

REF = DatasetRef("tenant-1", "dataset-1")


def _existing_dataset() -> Dataset:
    """Build a dataset already configured for the selected embedding model."""
    return make_dataset(
        indexing_technique="high_quality", embedding_model="embedding-1", embedding_model_provider="provider-1"
    )


def _config(source: DocumentWriteSource | None) -> DocumentWriteConfig:
    """Prepare an import or a metadata-only edit when the source is omitted."""
    return DocumentWriteConfig(
        original_document_id=None,
        duplicate=False,
        indexing_technique="high_quality",
        data_source=source,
        process_rule=None,
        retrieval_model=None,
        summary_index_setting=None,
        doc_form="text_model",
        doc_language="English",
        embedding_model="embedding-1",
        embedding_model_provider="provider-1",
        name=None,
        is_multimodal=False,
    )


def test_first_crawl_initializes_collection_and_queues_each_url(sqlite_session: Session) -> None:
    """An initial crawl binds the model once and shares one automatic rule across the batch."""
    account = make_account(tenant=make_tenant())
    urls = ("https://example.org/start", "https://example.org/help")
    website = DocumentWriteWebsiteSource("firecrawl", "instance-1", "job-1", urls, True)
    config = replace(
        _config(DocumentWriteSource("website_crawl", website_source=website)),
        summary_index_setting={"enable": True},
    )
    dataset = build_dataset_for_documents(REF, config, account, sqlite_session)
    documents, batch, jobs = save_prepared_documents(dataset, config, account, session=sqlite_session)
    sqlite_session.expire_all()

    binding = sqlite_session.get_one(DatasetCollectionBinding, dataset.collection_binding_id)
    assert (binding.provider_name, binding.model_name) == ("provider-1", "embedding-1")
    assert dataset.retrieval_model["search_method"] == "semantic_search"
    rule = sqlite_session.scalars(select(DatasetProcessRule)).one()
    assert rule.mode == ProcessRuleMode.AUTOMATIC
    assert [doc.data_source_info_dict["url"] for doc in documents] == list(urls)
    assert all(doc.data_source_info_dict["provider_instance_id"] == "instance-1" for doc in documents)
    assert all(doc.batch == batch and doc.dataset_process_rule_id == rule.id and doc.need_summary for doc in documents)
    assert jobs == DocumentIndexingJobs(REF, created=tuple(doc.id for doc in documents))


def test_duplicate_upload_reuses_document_and_rule_but_replaces_file(sqlite_session: Session) -> None:
    """A second upload of the same name schedules reindexing without creating another row."""
    account = make_account(tenant=make_tenant())
    dataset = make_dataset(built_in_field_enabled=True)
    sqlite_session.add(dataset)
    for file_id in ("first", "second"):
        sqlite_session.add(make_upload_file(file_id=file_id, key=file_id, name="guide.txt"))
    sqlite_session.flush()
    config = replace(
        _config(DocumentWriteSource("upload_file", file_ids=("first",))),
        process_rule=DocumentWriteProcessRule(ProcessRuleMode.CUSTOM, '{"segmentation":{"max_tokens":500}}'),
    )
    [original], _, created = save_prepared_documents(dataset, config, account, session=sqlite_session)
    assert dataset.collection_binding_id
    assert dataset.embedding_model == "embedding-1"
    assert original.doc_metadata is not None
    assert original.doc_metadata["uploader"] == account.name
    original_rule = original.dataset_process_rule_id
    original.indexing_status = IndexingStatus.ERROR
    original.error = "failed"
    sqlite_session.flush()

    duplicate = replace(
        config,
        data_source=DocumentWriteSource("upload_file", file_ids=("second",)),
        duplicate=True,
        process_rule=None,
        doc_language="Chinese",
    )
    _, batch, jobs = save_prepared_documents(dataset, duplicate, account, session=sqlite_session)
    sqlite_session.expire_all()
    saved = sqlite_session.scalars(select(Document)).one()
    assert jobs == DocumentIndexingJobs(REF, duplicated=created.created)
    assert saved.id == created.created[0]
    assert saved.batch == batch
    assert saved.data_source_info_dict == {"upload_file_id": "second"}
    assert saved.dataset_process_rule_id == original_rule
    assert saved.doc_language == "Chinese"
    assert saved.indexing_status == IndexingStatus.WAITING
    assert saved.error is None


def test_replace_upload_resets_progress_and_marks_existing_segments(sqlite_session: Session) -> None:
    """A replacement keeps the document identity and batch while invalidating prior indexing results."""
    account = make_account(tenant=make_tenant())
    dataset = _existing_dataset()
    document = make_document()
    document.indexing_status = IndexingStatus.COMPLETED
    document.completed_at = datetime(2026, 1, 1)
    segment = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=1,
        content="old",
        word_count=1,
        tokens=1,
        created_by=account.id,
        status=SegmentStatus.COMPLETED,
    )
    sqlite_session.add_all([dataset, document, segment, make_upload_file(file_id="replacement")])
    sqlite_session.flush()
    config = replace(
        _config(DocumentWriteSource("upload_file", file_ids=("replacement",))),
        original_document_id=document.id,
        name="Renamed",
        process_rule=DocumentWriteProcessRule(ProcessRuleMode.AUTOMATIC, None),
    )
    _, batch, jobs = save_prepared_documents(dataset, config, account, session=sqlite_session)
    sqlite_session.expire_all()
    assert jobs == DocumentIndexingJobs(REF, updated=document.id)
    assert batch == "batch-1"
    assert document.name == "Renamed"
    assert document.data_source_info_dict == {"upload_file_id": "replacement"}
    assert document.indexing_status == IndexingStatus.WAITING
    assert document.completed_at is None
    assert segment.status == SegmentStatus.RE_SEGMENT
    rule = sqlite_session.get_one(DatasetProcessRule, document.dataset_process_rule_id)
    assert rule.mode == ProcessRuleMode.AUTOMATIC


def test_foreign_replacement_rolls_back_new_processing_rule(sqlite_session: Session) -> None:
    """A foreign upload leaves the available document and its processing rule untouched."""
    dataset = _existing_dataset()
    document = make_document()
    document.indexing_status = IndexingStatus.COMPLETED
    sqlite_session.add_all([dataset, document, make_upload_file(file_id="foreign", tenant_id="other")])
    sqlite_session.flush()
    config = replace(
        _config(DocumentWriteSource("upload_file", file_ids=("foreign",))),
        original_document_id=document.id,
        process_rule=DocumentWriteProcessRule(ProcessRuleMode.CUSTOM, '{"segmentation":{"max_tokens":500}}'),
    )
    with pytest.raises(DocumentSourceFileNotFoundError), sqlite_session.begin_nested():
        save_prepared_documents(dataset, config, make_account(tenant=make_tenant()), session=sqlite_session)
    assert sqlite_session.scalar(select(DatasetProcessRule)) is None
    assert document.dataset_process_rule_id is None
    assert document.display_status == "available"


def test_notion_import_only_queues_new_pages(sqlite_session: Session) -> None:
    """Reselecting an imported page retains its identity alongside newly selected pages."""
    account = make_account(tenant=make_tenant())
    dataset = _existing_dataset()
    sqlite_session.add(dataset)
    sqlite_session.flush()
    first = DocumentWriteNotionPage("page-1", "Guide", None, "page")
    second = DocumentWriteNotionPage("page-2", "Help", None, "page")
    source = DocumentWriteNotionSource("credential-1", "workspace-1", (first,))
    config = _config(DocumentWriteSource("notion_import", notion_sources=(source,)))
    _, _, initial = save_prepared_documents(dataset, config, account, session=sqlite_session)
    selection = DocumentWriteSource("notion_import", notion_sources=(replace(source, pages=(first, second)),))
    documents, _, jobs = save_prepared_documents(
        dataset, replace(config, data_source=selection), account, session=sqlite_session
    )
    pages = {doc.data_source_info_dict["notion_page_id"]: doc.id for doc in documents}
    assert pages["page-1"] == initial.created[0]
    assert jobs == DocumentIndexingJobs(REF, created=(pages["page-2"],))


def test_notion_replacement_requires_an_active_workspace_binding(sqlite_session: Session) -> None:
    """A disabled connection cannot replace a document until the workspace reconnects it."""
    account = make_account(tenant=make_tenant())
    dataset = _existing_dataset()
    document = make_document()
    document.indexing_status = IndexingStatus.COMPLETED
    binding = DataSourceOauthBinding(
        tenant_id=dataset.tenant_id,
        provider="notion",
        access_token="test",
        disabled=True,
        source_info={"workspace_id": "workspace-1"},
    )
    foreign = DataSourceOauthBinding(
        tenant_id="other", provider="notion", access_token="other", source_info={"workspace_id": "workspace-1"}
    )
    sqlite_session.add_all([dataset, document, binding, foreign])
    sqlite_session.flush()
    page = DocumentWriteNotionPage("page-1", "New guide", None, "page")
    source = DocumentWriteNotionSource("credential-1", "workspace-1", (page,))
    config = replace(
        _config(DocumentWriteSource("notion_import", notion_sources=(source,))),
        original_document_id=document.id,
    )
    with pytest.raises(ValueError, match="Data source binding not found"):
        save_prepared_documents(dataset, config, account, session=sqlite_session)
    assert document.display_status == "available"

    binding.disabled = False
    sqlite_session.flush()
    _, _, jobs = save_prepared_documents(dataset, config, account, session=sqlite_session)
    assert jobs == DocumentIndexingJobs(REF, updated=document.id)
    assert document.name == "New guide"
    assert document.data_source_info_dict["notion_page_id"] == "page-1"
    assert document.data_source_info_dict["credential_id"] == "credential-1"


def test_crawl_replacement_requires_a_provider_instance(sqlite_session: Session) -> None:
    """Reject a missing provider identity before replacing a URL and its crawl job."""
    account = make_account(tenant=make_tenant())
    dataset = _existing_dataset()
    document = make_document()
    document.indexing_status = IndexingStatus.COMPLETED
    sqlite_session.add_all([dataset, document])
    sqlite_session.flush()
    website = DocumentWriteWebsiteSource("firecrawl", " ", "job-2", ("https://example.org/help",), False)
    config = replace(
        _config(DocumentWriteSource("website_crawl", website_source=website)),
        original_document_id=document.id,
    )
    with pytest.raises(ValueError, match="provider instance is required"):
        save_prepared_documents(dataset, config, account, session=sqlite_session)
    assert document.display_status == "available"

    source = DocumentWriteSource("website_crawl", website_source=replace(website, provider_instance_id="instance-2"))
    save_prepared_documents(dataset, replace(config, data_source=source), account, session=sqlite_session)
    assert document.name == website.urls[0]
    assert document.data_source_info_dict["provider_instance_id"] == "instance-2"
    assert document.data_source_info_dict["job_id"] == "job-2"


def test_replacement_checks_owner_and_state_before_rewriting(sqlite_session: Session) -> None:
    """Out-of-scope or unavailable documents cannot be renamed or queued for replacement."""
    account = make_account(tenant=make_tenant())
    dataset = _existing_dataset()
    document = make_document()
    other = make_document(document_id="other", dataset_id="other-dataset")
    other.indexing_status = IndexingStatus.COMPLETED
    sqlite_session.add_all([dataset, document, other])
    sqlite_session.flush()
    config = replace(_config(None), original_document_id=other.id, name="Replacement")
    with pytest.raises(DocumentPersistenceNotFoundError):
        save_prepared_documents(dataset, config, account, session=sqlite_session)
    config = replace(config, original_document_id=document.id)
    with pytest.raises(ValueError, match="Document is not available"):
        save_prepared_documents(dataset, config, account, session=sqlite_session)
    assert other.name == document.name == "Document"
    assert other.display_status == "available"
