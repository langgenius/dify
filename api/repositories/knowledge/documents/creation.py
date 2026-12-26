"""Prepare document creation and replacement in the owning repository transaction."""

import json
import logging
import secrets
import time
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from enums.knowledge import IndexStructureType, IndexTechniqueType
from libs.datetime_utils import naive_utc_now
from models import Account
from models.dataset import (
    Dataset,
    DatasetProcessRule,
    Document,
    DocumentSegment,
    build_built_in_field_values,
)
from models.enums import (
    DataSourceType,
    DocumentCreatedFrom,
    IndexingStatus,
    ProcessRuleMode,
    SegmentStatus,
)
from models.source import DataSourceOauthBinding
from repositories.file.upload_file_repository import (
    lock_and_validate_owned_upload_files_in_session,
)
from repositories.knowledge.datasets.dataset_read_repository import (
    get_dataset_doc_form,
    get_latest_dataset_process_rule,
    get_or_create_dataset_collection_binding,
)
from repositories.knowledge.datasets.dataset_repository import lock_dataset_for_child_write
from repositories.knowledge.documents.document_query_repository import (
    _get_document,
    get_documents_position,
)
from services.knowledge.documents.contracts import (
    DocumentBatchCleanupJob,
    DocumentIndexingJobs,
    DocumentPersistenceDatasetNotFoundError,
    DocumentPersistenceNotFoundError,
    DocumentSourceFileNotFoundError,
    DocumentWriteConfig,
    build_initial_retrieval_model,
    build_notion_document_source,
    build_upload_document_source,
    build_website_document_source,
)
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.contracts import (
    pending_upload_cleanup_ids,
)

logger = logging.getLogger(__name__)


def _document_cleanup_file_ids(document: Document) -> tuple[str, ...]:
    source_info = document.data_source_info_dict
    file_ids = list(pending_upload_cleanup_ids(source_info))
    if str(document.data_source_type) == "upload_file":
        file_id = source_info.get("upload_file_id")
        if isinstance(file_id, str) and file_id:
            file_ids.append(file_id)
    return tuple(dict.fromkeys(file_ids))


def _check_doc_form(dataset: Dataset, doc_form: str, *, session: Session) -> None:
    current = get_dataset_doc_form(dataset, session=session)
    if current and current != doc_form:
        raise ValueError("doc_form is different from the dataset doc_form.")


def prepare_document_batch_cleanup(
    dataset_ref: DatasetRef,
    documents: Sequence[Document],
    doc_form: str | None,
    session: Session,
) -> DocumentBatchCleanupJob | None:
    """Stage locked deletions and snapshot cleanup arguments before the caller commits."""
    deleted_document_ids = [document.id for document in documents]
    if not deleted_document_ids:
        return None
    file_ids = [file_id for document in documents for file_id in _document_cleanup_file_ids(document)]
    cleanup_doc_form = doc_form or (str(documents[0].doc_form) if documents else None)
    for document in documents:
        session.delete(document)
    if deleted_document_ids and cleanup_doc_form:
        return DocumentBatchCleanupJob(
            document_ids=tuple(deleted_document_ids),
            dataset_id=dataset_ref.dataset_id,
            doc_form=cleanup_doc_form,
            file_ids=tuple(file_ids),
        )
    return None


def generate_document_batch() -> str:
    return time.strftime("%Y%m%d%H%M%S") + str(100000 + secrets.randbelow(exclusive_upper_bound=900000))


def build_document(
    dataset: Dataset,
    process_rule_id: str | None,
    data_source_type: str,
    document_form: str,
    document_language: str,
    data_source_info: dict[str, object],
    created_from: DocumentCreatedFrom,
    position: int,
    account: Account,
    name: str,
    batch: str,
) -> Document:
    # Set need_summary based on dataset's summary_index_setting
    need_summary = False
    if dataset.summary_index_setting and dataset.summary_index_setting.get("enable") is True:
        need_summary = True

    document = Document(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        position=position,
        data_source_type=DataSourceType(data_source_type),
        data_source_info=json.dumps(data_source_info),
        dataset_process_rule_id=process_rule_id,
        batch=batch,
        name=name,
        created_from=created_from,
        created_by=account.id,
        doc_form=IndexStructureType(document_form),
        doc_language=document_language,
        need_summary=need_summary,
    )
    if dataset.built_in_field_enabled:
        now = naive_utc_now()
        document.doc_metadata = build_built_in_field_values(
            document_name=name,
            uploader=account.name,
            upload_date=now,
            last_update_date=now,
            data_source_type=data_source_type,
        )
    return document


def update_prepared_document(
    dataset: Dataset,
    document_data: DocumentWriteConfig,
    account: Account,
    dataset_process_rule: DatasetProcessRule | None = None,
    created_from: DocumentCreatedFrom = DocumentCreatedFrom.WEB,
    *,
    session: Session,
) -> Document:
    """Replace an available document with authorized inputs in the caller's transaction.

    Return the document queued for reindexing and mark its segments for replacement.
    The caller must roll back on a missing document, invalid source or unavailable binding.
    """
    assert isinstance(account, Account)

    locked_dataset = lock_dataset_for_child_write(session, DatasetRef(dataset.tenant_id, dataset.id))
    if locked_dataset is None:
        raise DocumentPersistenceDatasetNotFoundError()
    dataset = locked_dataset
    document = _get_document(
        session, DatasetRef(dataset.tenant_id, dataset.id).document(str(document_data.original_document_id))
    )
    if document is None:
        raise DocumentPersistenceNotFoundError("Document not found")
    if document.display_status != "available":
        raise ValueError("Document is not available")
    # save process rule
    if document_data.process_rule:
        process_rule = document_data.process_rule
        if process_rule.mode in {ProcessRuleMode.CUSTOM, ProcessRuleMode.HIERARCHICAL}:
            dataset_process_rule = DatasetProcessRule(
                dataset_id=dataset.id,
                mode=ProcessRuleMode(process_rule.mode),
                rules=process_rule.rules_json,
                created_by=account.id,
            )
        elif process_rule.mode == ProcessRuleMode.AUTOMATIC:
            dataset_process_rule = DatasetProcessRule(
                dataset_id=dataset.id,
                mode=ProcessRuleMode.AUTOMATIC,
                rules=json.dumps(DatasetProcessRule.AUTOMATIC_RULES),
                created_by=account.id,
            )
        if dataset_process_rule is not None:
            session.add(dataset_process_rule)
            session.flush()
            document.dataset_process_rule_id = dataset_process_rule.id
    # update document data source
    if document_data.data_source:
        source = document_data.data_source
        source_projection = None
        if source.data_source_type == "upload_file":
            if not source.file_ids:
                raise ValueError("No file info list found.")
            for file_id in source.file_ids:
                try:
                    file = lock_and_validate_owned_upload_files_in_session(
                        session,
                        tenant_id=dataset.tenant_id,
                        upload_file_ids=(file_id,),
                    )[file_id]
                except ValueError as error:
                    raise DocumentSourceFileNotFoundError() from error
                source_projection = build_upload_document_source(file_id=file_id, filename=file.name)
        elif source.data_source_type == "notion_import":
            if not source.notion_sources:
                raise ValueError("No notion info list found.")
            for notion_info in source.notion_sources:
                workspace_id = notion_info.workspace_id
                data_source_binding = session.scalar(
                    select(DataSourceOauthBinding)
                    .where(
                        sa.and_(
                            DataSourceOauthBinding.tenant_id == account.current_tenant_id,
                            DataSourceOauthBinding.provider == "notion",
                            DataSourceOauthBinding.disabled.is_(False),
                            DataSourceOauthBinding.source_info["workspace_id"].as_string() == workspace_id,
                        )
                    )
                    .limit(1)
                )
                if not data_source_binding:
                    raise ValueError("Data source binding not found.")
                for page in notion_info.pages:
                    source_projection = build_notion_document_source(notion_info, page)
        elif source.data_source_type == "website_crawl":
            website_info = source.website_source
            if website_info:
                if not website_info.provider_instance_id.strip():
                    raise ValueError("Website source provider instance is required.")
                for url in website_info.urls:
                    source_projection = build_website_document_source(website_info, url)
        if source_projection is not None:
            document.data_source_type = DataSourceType(source_projection.data_source_type)
            document.data_source_info = json.dumps(source_projection.data_source_info)
            document.name = source_projection.name

    # update document name
    if document_data.name:
        document.name = document_data.name
    # update document to be waiting
    document.indexing_status = IndexingStatus.WAITING
    document.error = None
    document.completed_at = None
    document.processing_started_at = None
    document.parsing_completed_at = None
    document.cleaning_completed_at = None
    document.splitting_completed_at = None
    document.updated_at = naive_utc_now()
    document.created_from = created_from
    document.doc_form = IndexStructureType(document_data.doc_form)
    session.add(document)
    session.flush()
    # update document segment

    session.execute(
        update(DocumentSegment)
        .where(
            DocumentSegment.tenant_id == document.tenant_id,
            DocumentSegment.dataset_id == document.dataset_id,
            DocumentSegment.document_id == document.id,
        )
        .values(status=SegmentStatus.RE_SEGMENT)
    )
    session.flush()
    return document


def save_prepared_documents(
    dataset: Dataset,
    knowledge_config: DocumentWriteConfig,
    account: Account,
    dataset_process_rule: DatasetProcessRule | None = None,
    created_from: DocumentCreatedFrom = DocumentCreatedFrom.WEB,
    *,
    session: Session,
) -> tuple[list[Document], str, DocumentIndexingJobs]:
    """Persist prepared input without remote calls, Redis locks, or task dispatch.

    The caller must resolve quotas/models with prepare_document_creation and
    hold the dataset's creation lock for new documents. ORM values stay within
    this persistence adapter; the caller publishes returned jobs after commit.
    """
    if not knowledge_config.original_document_id and not knowledge_config.data_source:
        raise ValueError("Data source is required when creating new documents")
    locked_dataset = lock_dataset_for_child_write(session, DatasetRef(dataset.tenant_id, dataset.id))
    if locked_dataset is None:
        raise DocumentPersistenceDatasetNotFoundError()
    dataset = locked_dataset
    _check_doc_form(dataset, knowledge_config.doc_form, session=session)
    # if dataset is empty, update dataset data_source_type
    if not dataset.data_source_type and knowledge_config.data_source:
        dataset.data_source_type = knowledge_config.data_source.data_source_type

    if not dataset.indexing_technique:
        if knowledge_config.indexing_technique not in Dataset.INDEXING_TECHNIQUE_LIST:
            raise ValueError("Indexing technique is invalid")

        dataset.indexing_technique = IndexTechniqueType(knowledge_config.indexing_technique)
        if knowledge_config.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
            assert knowledge_config.embedding_model
            assert knowledge_config.embedding_model_provider
            dataset_embedding_model = knowledge_config.embedding_model
            dataset_embedding_model_provider = knowledge_config.embedding_model_provider
            dataset.embedding_model = dataset_embedding_model
            dataset.embedding_model_provider = dataset_embedding_model_provider
            dataset_collection_binding = get_or_create_dataset_collection_binding(
                session,
                provider_name=dataset_embedding_model_provider,
                model_name=dataset_embedding_model,
            )
            dataset.collection_binding_id = dataset_collection_binding.id
            if not dataset.retrieval_model:
                dataset.retrieval_model = build_initial_retrieval_model(knowledge_config)

    documents: list[Document] = []
    jobs = DocumentIndexingJobs(DatasetRef(dataset.tenant_id, dataset.id))
    if knowledge_config.original_document_id:
        document = update_prepared_document(
            dataset,
            knowledge_config,
            account,
            session=session,
        )
        documents.append(document)
        batch = document.batch
        jobs = DocumentIndexingJobs(DatasetRef(dataset.tenant_id, dataset.id), updated=document.id)
    else:
        assert knowledge_config.data_source

        batch = generate_document_batch()
        # save process rule
        if not dataset_process_rule:
            process_rule = knowledge_config.process_rule
            if process_rule:
                if process_rule.mode in (ProcessRuleMode.CUSTOM, ProcessRuleMode.HIERARCHICAL):
                    if process_rule.rules_json:
                        dataset_process_rule = DatasetProcessRule(
                            dataset_id=dataset.id,
                            mode=ProcessRuleMode(process_rule.mode),
                            rules=process_rule.rules_json,
                            created_by=account.id,
                        )
                    else:
                        dataset_process_rule = get_latest_dataset_process_rule(dataset, session=session)
                        if not dataset_process_rule:
                            raise ValueError("No process rule found.")
                elif process_rule.mode == ProcessRuleMode.AUTOMATIC:
                    dataset_process_rule = DatasetProcessRule(
                        dataset_id=dataset.id,
                        mode=ProcessRuleMode.AUTOMATIC,
                        rules=json.dumps(DatasetProcessRule.AUTOMATIC_RULES),
                        created_by=account.id,
                    )
                else:
                    logger.warning(
                        "Invalid process rule mode: %s, can not find dataset process rule",
                        process_rule.mode,
                    )
                    return [], "", jobs
                session.add(dataset_process_rule)
                session.flush()
            else:
                # Fallback when no process_rule provided in knowledge_config:
                # 1) reuse the dataset's latest process rule if present
                # 2) otherwise create an automatic rule
                dataset_process_rule = get_latest_dataset_process_rule(dataset, session=session)
                if not dataset_process_rule:
                    dataset_process_rule = DatasetProcessRule(
                        dataset_id=dataset.id,
                        mode=ProcessRuleMode.AUTOMATIC,
                        rules=json.dumps(DatasetProcessRule.AUTOMATIC_RULES),
                        created_by=account.id,
                    )
                    session.add(dataset_process_rule)
                    session.flush()
        assert dataset_process_rule
        position = get_documents_position(
            session,
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
        )
        document_ids = []
        duplicate_document_ids = []
        removed_notion_cleanup: DocumentBatchCleanupJob | None = None
        if knowledge_config.data_source.data_source_type == "upload_file":
            if not knowledge_config.data_source.file_ids:
                raise ValueError("File source info is required")
            upload_file_list = knowledge_config.data_source.file_ids
            if any(not file_id for file_id in upload_file_list):
                raise DocumentSourceFileNotFoundError("One or more files not found.")
            # Use a locking current read so MySQL REPEATABLE READ can see
            # uploads committed after an earlier consistent read. Keep the
            # dataset lifecycle lock until documents and references commit.
            try:
                files = list(
                    lock_and_validate_owned_upload_files_in_session(
                        session,
                        tenant_id=dataset.tenant_id,
                        upload_file_ids=upload_file_list,
                    ).values()
                )
            except ValueError as error:
                raise DocumentSourceFileNotFoundError("One or more files not found.") from error

            file_names = [file.name for file in files]
            db_documents = list(
                session.scalars(
                    select(Document).where(
                        Document.dataset_id == dataset.id,
                        Document.tenant_id == account.current_tenant_id,
                        Document.data_source_type == DataSourceType.UPLOAD_FILE,
                        Document.enabled.is_(True),
                        Document.name.in_(file_names),
                    )
                ).all()
            )
            documents_map = {document.name: document for document in db_documents}
            for file in files:
                source = build_upload_document_source(file_id=file.id, filename=file.name)
                document = documents_map.get(file.name)
                if knowledge_config.duplicate and document:
                    document.dataset_process_rule_id = dataset_process_rule.id
                    document.updated_at = naive_utc_now()
                    document.created_from = created_from
                    document.doc_form = IndexStructureType(knowledge_config.doc_form)
                    document.doc_language = knowledge_config.doc_language
                    document.data_source_info = json.dumps(source.data_source_info)
                    document.batch = batch
                    document.indexing_status = IndexingStatus.WAITING
                    document.error = None
                    session.add(document)
                    documents.append(document)
                    duplicate_document_ids.append(document.id)
                    continue
                else:
                    document = build_document(
                        dataset,
                        dataset_process_rule.id,
                        source.data_source_type,
                        knowledge_config.doc_form,
                        knowledge_config.doc_language,
                        source.data_source_info,
                        created_from,
                        position,
                        account,
                        source.name,
                        batch,
                    )
                    session.add(document)
                    session.flush()
                    document_ids.append(document.id)
                    documents.append(document)
                    position += 1
        elif knowledge_config.data_source.data_source_type == "notion_import":
            notion_info_list = knowledge_config.data_source.notion_sources
            if not notion_info_list:
                raise ValueError("No notion info list found.")
            exist_page_ids = []
            exist_document = {}
            documents = list(
                session.scalars(
                    select(Document)
                    .where(
                        Document.dataset_id == dataset.id,
                        Document.tenant_id == account.current_tenant_id,
                        Document.data_source_type == DataSourceType.NOTION_IMPORT,
                        Document.enabled.is_(True),
                    )
                    .order_by(Document.id.asc())
                    .with_for_update(of=Document)
                    .execution_options(populate_existing=True)
                ).all()
            )
            if documents:
                for document in documents:
                    data_source_info = document.data_source_info_dict
                    exist_page_ids.append(data_source_info["notion_page_id"])
                    exist_document[data_source_info["notion_page_id"]] = document.id
            for notion_info in notion_info_list:
                for page in notion_info.pages:
                    if page.page_id not in exist_page_ids:
                        source = build_notion_document_source(notion_info, page)
                        document = build_document(
                            dataset,
                            dataset_process_rule.id,
                            source.data_source_type,
                            knowledge_config.doc_form,
                            knowledge_config.doc_language,
                            source.data_source_info,
                            created_from,
                            position,
                            account,
                            source.name,
                            batch,
                        )
                        document.id = str(uuid.uuid4())
                        session.add(document)
                        document_ids.append(document.id)
                        documents.append(document)
                        position += 1
                    else:
                        exist_document.pop(page.page_id)
            session.flush()
            # delete not selected documents
            if len(exist_document) > 0:
                removed_notion_id_set = set(exist_document.values())
                removed_documents = [document for document in documents if document.id in removed_notion_id_set]
                removed_notion_cleanup = prepare_document_batch_cleanup(
                    DatasetRef(dataset.tenant_id, dataset.id),
                    removed_documents,
                    knowledge_config.doc_form,
                    session,
                )
                documents = [document for document in documents if document.id not in removed_notion_id_set]
        elif knowledge_config.data_source.data_source_type == "website_crawl":
            website_info = knowledge_config.data_source.website_source
            if not website_info:
                raise ValueError("No website info list found.")
            urls = website_info.urls
            for url in urls:
                source = build_website_document_source(website_info, url)
                document = build_document(
                    dataset,
                    dataset_process_rule.id,
                    source.data_source_type,
                    knowledge_config.doc_form,
                    knowledge_config.doc_language,
                    source.data_source_info,
                    created_from,
                    position,
                    account,
                    source.name,
                    batch,
                )
                session.add(document)
                session.flush()
                document_ids.append(document.id)
                documents.append(document)
                position += 1
        session.flush()
        jobs = DocumentIndexingJobs(
            dataset=DatasetRef(dataset.tenant_id, dataset.id),
            created=tuple(document_ids),
            duplicated=tuple(duplicate_document_ids),
            removed_notion_cleanup=removed_notion_cleanup,
        )
    return documents, batch, jobs


def build_dataset_for_documents(
    ref: DatasetRef, knowledge_config: DocumentWriteConfig, account: Account, session: Session
) -> Dataset:
    """Create a dataset inside the caller's SQL-only persistence phase."""
    assert knowledge_config.data_source
    dataset_collection_binding_id = None
    retrieval_model = None
    if knowledge_config.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
        assert knowledge_config.embedding_model_provider
        assert knowledge_config.embedding_model
        dataset_collection_binding = get_or_create_dataset_collection_binding(
            session,
            provider_name=knowledge_config.embedding_model_provider,
            model_name=knowledge_config.embedding_model,
        )
        dataset_collection_binding_id = dataset_collection_binding.id
    retrieval_model = build_initial_retrieval_model(knowledge_config)
    # save dataset
    dataset = Dataset(
        id=ref.dataset_id,
        tenant_id=ref.tenant_id,
        name="",
        data_source_type=knowledge_config.data_source.data_source_type,
        indexing_technique=IndexTechniqueType(knowledge_config.indexing_technique),
        created_by=account.id,
        maintainer=account.id,
        embedding_model=knowledge_config.embedding_model,
        embedding_model_provider=knowledge_config.embedding_model_provider,
        collection_binding_id=dataset_collection_binding_id,
        retrieval_model=retrieval_model,
        summary_index_setting=knowledge_config.summary_index_setting,
        is_multimodal=knowledge_config.is_multimodal,
    )

    session.add(dataset)
    session.flush()

    return dataset
