"""Persistence owner for RAG pipeline aggregate state."""

import copy
import json
from datetime import UTC, datetime
from typing import Any, override
from uuid import uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from core.rag.entities.processing_entities import Rule, Segmentation
from core.rag.index_processor.constant.built_in_field import BuiltInField, MetadataDataSource
from enums.knowledge import ProcessRuleMode
from factories import variable_factory
from libs.datetime_utils import naive_utc_now
from models.dataset import Dataset, DatasetProcessRule, Document, DocumentPipelineExecutionLog, Pipeline
from models.enums import DatasetRuntimeMode, DataSourceType
from models.workflow import Workflow, WorkflowType
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from repositories.knowledge.dataset_read_repository import get_dataset_doc_form, get_dataset_for_tenant
from repositories.knowledge.dataset_repository import lock_dataset_for_child_write
from repositories.workflow.draft_variable_repository import find_draft_workflow_id
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.entities.knowledge_entities.rag_pipeline_entities import RetrievalSetting
from services.errors.file import UploadFileReferenceNotFoundError
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.dataset_access import DatasetNotFoundError
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.contracts import (
    PENDING_UPLOAD_CLEANUP_IDS_KEY,
    pending_upload_cleanup_ids,
)
from services.rag_pipeline.entity.workflow import WEBSITE_NODES, TransformSource
from services.workflow.draft_variables.contracts import DraftOwnerReader


def _project_dataset_settings_to_graph(graph: str, dataset: Dataset) -> str:
    graph_data = json.loads(graph)
    nodes = graph_data.get("nodes")
    if not isinstance(nodes, list):
        return graph

    retrieval = RetrievalSetting.from_dataset(dataset.retrieval_model_dict, dataset.indexing_technique)
    settings: dict[str, object] = {
        "embedding_model": dataset.embedding_model,
        "embedding_model_provider": dataset.embedding_model_provider,
        "retrieval_model": retrieval.model_dump(exclude_unset=True),
        "chunk_structure": dataset.chunk_structure,
        "indexing_technique": dataset.indexing_technique,
        "keyword_number": dataset.keyword_number,
        "summary_index_setting": dataset.summary_index_setting,
    }
    changed = False
    for node in nodes:
        if not isinstance(node, dict):
            continue
        node_data = node.get("data")
        if not isinstance(node_data, dict) or node_data.get("type") != "knowledge-index":
            continue
        for key, value in settings.items():
            if node_data.get(key) == value:
                continue
            node_data[key] = copy.deepcopy(value)
            changed = True

    return json.dumps(graph_data, ensure_ascii=False) if changed else graph


class SQLAlchemyRagPipelineDatasetProjectionWriter:
    """Stage dataset settings into the pipeline's workflow projection."""

    def stage_dataset_settings(self, session: Session, *, dataset: Dataset, actor_id: str) -> None:
        if not dataset.pipeline_id:
            return
        pipeline = session.scalar(
            select(Pipeline)
            .where(Pipeline.id == dataset.pipeline_id, Pipeline.tenant_id == dataset.tenant_id)
            .with_for_update()
        )
        if pipeline is None:
            return

        workflow_conditions = [Workflow.version == Workflow.VERSION_DRAFT]
        if pipeline.workflow_id:
            workflow_conditions.append(Workflow.id == pipeline.workflow_id)
        workflows = session.scalars(
            select(Workflow)
            .where(
                Workflow.tenant_id == pipeline.tenant_id,
                Workflow.app_id == pipeline.id,
                or_(*workflow_conditions),
            )
            .order_by(Workflow.id)
            .with_for_update()
        ).all()
        draft = next((item for item in workflows if item.version == Workflow.VERSION_DRAFT), None)
        published = next(
            (item for item in workflows if item.id == pipeline.workflow_id and item.version != Workflow.VERSION_DRAFT),
            None,
        )

        if published is not None:
            published_graph = _project_dataset_settings_to_graph(published.graph, dataset)
            if published_graph != published.graph:
                published_copy = Workflow(
                    tenant_id=published.tenant_id,
                    app_id=published.app_id,
                    type=published.type,
                    kind=published.kind,
                    version=Workflow.version_from_datetime(naive_utc_now()),
                    graph=published_graph,
                    _features=published.serialized_features,
                    created_by=actor_id,
                    marked_name="",
                    marked_comment="",
                )
                published_copy.copy_serialized_variable_storage_from(published)
                session.add(published_copy)
                session.flush()
                pipeline.workflow_id = published_copy.id

        if draft is not None:
            draft_graph = _project_dataset_settings_to_graph(draft.graph, dataset)
            if draft_graph != draft.graph:
                draft.graph = draft_graph
                draft.updated_by = actor_id
                draft.updated_at = naive_utc_now()


def _transform_source(dataset: Dataset, session: Session) -> TransformSource:
    """Snapshot every setting used for conversion, including the existing binding."""
    pipeline_id = dataset.pipeline_id if dataset.runtime_mode == DatasetRuntimeMode.RAG_PIPELINE else None
    if (
        pipeline_id
        and session.scalar(
            select(Pipeline.id).where(Pipeline.id == pipeline_id, Pipeline.tenant_id == dataset.tenant_id)
        )
        is None
    ):
        raise RagPipelineResourceNotFoundError("Pipeline not found")
    return TransformSource(
        pipeline_id,
        dataset.provider,
        dataset.data_source_type,
        get_dataset_doc_form(dataset, session=session) if not pipeline_id else None,
        dataset.indexing_technique,
        dataset.embedding_model,
        dataset.embedding_model_provider,
        dataset.keyword_number,
        dataset.retrieval_model_dict if dataset.retrieval_model else None,
        dataset.summary_index_setting,
    )


class DatasetPipelineConversionRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def source(self, ref: DatasetRef) -> TransformSource:
        """Read the authorized dataset's conversion inputs without holding a lock during plugin installation."""
        with self._sessions() as session:
            dataset = get_dataset_for_tenant(session, tenant_id=ref.tenant_id, dataset_id=ref.dataset_id)
            if dataset is None:
                raise DatasetNotFoundError()
            return _transform_source(dataset, session)

    def document_sources(self, ref: DatasetRef) -> tuple[set[str], set[str]]:
        """Read the source kinds and crawl providers needed to provision the conversion graph."""
        scope = (Document.tenant_id == ref.tenant_id, Document.dataset_id == ref.dataset_id)
        with self._sessions() as session:
            kinds = {str(kind) for kind in session.scalars(select(Document.data_source_type).where(*scope).distinct())}
            providers: set[str] = set()
            if DataSourceType.WEBSITE_CRAWL in kinds:
                rows = session.scalars(
                    select(Document.data_source_info).where(
                        *scope, Document.data_source_type == DataSourceType.WEBSITE_CRAWL
                    )
                )
                providers = {str(json.loads(info or "{}").get("provider")) for info in rows}
            return kinds, providers

    def bind(
        self,
        ref: DatasetRef,
        actor_id: str,
        expected: TransformSource,
        template: dict[str, Any] | None,
        retrieval_model: dict[str, Any] | None,
    ) -> str:
        """Bind atomically, filling only absent retrieval settings, or reuse a concurrent winner."""
        with self._sessions.begin() as session:
            dataset = lock_dataset_for_child_write(session, ref)
            if dataset is None:
                raise DatasetNotFoundError()
            current = _transform_source(dataset, session)
            if current.pipeline_id:
                return current.pipeline_id
            if current != expected:
                raise DatasetConcurrentUpdateError("Dataset changed during pipeline conversion")
            if template is None:
                pipeline = Pipeline(
                    tenant_id=ref.tenant_id,
                    name=dataset.name,
                    description=dataset.description or "",
                    created_by=actor_id,
                )
                session.add(pipeline)
            else:
                pipeline = _create_pipeline(template, tenant_id=ref.tenant_id, account_id=actor_id, session=session)
                dataset.chunk_structure = current.doc_form
                if not dataset.retrieval_model:
                    dataset.retrieval_model = retrieval_model
            session.flush()
            dataset.pipeline_id = pipeline.id
            dataset.runtime_mode = DatasetRuntimeMode.RAG_PIPELINE
            dataset.updated_by = actor_id
            dataset.updated_at = naive_utc_now()
            if template is not None:
                _convert_documents(dataset, session, template["workflow"])
            return pipeline.id


def _create_pipeline(
    data: dict[str, Any],
    *,
    tenant_id: str,
    account_id: str,
    session: Session,
) -> Pipeline:
    """Create a new app or update an existing one."""
    pipeline_data = data.get("rag_pipeline", {})
    # Initialize pipeline based on mode
    workflow_data = data.get("workflow")
    if not workflow_data or not isinstance(workflow_data, dict):
        raise ValueError("Missing workflow data for rag pipeline")

    environment_variables_list = workflow_data.get("environment_variables", [])
    environment_variables = [
        variable_factory.build_environment_variable_from_mapping(obj) for obj in environment_variables_list
    ]
    conversation_variables_list = workflow_data.get("conversation_variables", [])
    conversation_variables = [
        variable_factory.build_conversation_variable_from_mapping(obj) for obj in conversation_variables_list
    ]
    rag_pipeline_variables_list = workflow_data.get("rag_pipeline_variables", [])

    graph = workflow_data.get("graph", {})

    # Create new app
    pipeline = Pipeline(
        tenant_id=tenant_id,
        name=pipeline_data.get("name", ""),
        description=pipeline_data.get("description", ""),
        created_by=account_id,
        updated_by=account_id,
        is_published=True,
        is_public=True,
    )
    pipeline.id = str(uuid4())

    session.add(pipeline)
    session.flush()
    # create draft workflow
    draft_workflow = Workflow(
        tenant_id=pipeline.tenant_id,
        app_id=pipeline.id,
        _features="{}",
        type=WorkflowType.RAG_PIPELINE,
        version="draft",
        graph=json.dumps(graph),
        created_by=account_id,
        _environment_variables=environment_variables,
        _conversation_variables=conversation_variables,
        _rag_pipeline_variables=rag_pipeline_variables_list,
    )
    published_workflow = Workflow(
        tenant_id=pipeline.tenant_id,
        app_id=pipeline.id,
        _features="{}",
        type=WorkflowType.RAG_PIPELINE,
        version=str(datetime.now(UTC).replace(tzinfo=None)),
        graph=json.dumps(graph),
        created_by=account_id,
        _environment_variables=environment_variables,
        _conversation_variables=conversation_variables,
        _rag_pipeline_variables=rag_pipeline_variables_list,
    )
    lock_new_workflow_upload_file_references(
        session,
        tenant_id=tenant_id,
        current_payloads=(
            draft_workflow.graph,
            draft_workflow._conversation_variables,
            published_workflow.graph,
            published_workflow._conversation_variables,
        ),
    )
    session.add(draft_workflow)
    session.add(published_workflow)
    session.flush()
    pipeline.workflow_id = published_workflow.id
    session.add(pipeline)
    return pipeline


def _convert_documents(dataset: Dataset, session: Session, workflow: dict[str, Any]) -> None:
    """Keep document source updates and execution logs in the transaction that binds their workflow."""
    defaults = {
        v["variable"]: v.get("default_value")
        for v in workflow.get("rag_pipeline_variables", [])
        if v.get("belong_to_node_id") == "shared"
    }
    documents = session.execute(
        select(Document, DatasetProcessRule)
        .outerjoin(
            DatasetProcessRule,
            (DatasetProcessRule.id == Document.dataset_process_rule_id)
            & (DatasetProcessRule.dataset_id == Document.dataset_id),
        )
        .where(Document.dataset_id == dataset.id, Document.tenant_id == dataset.tenant_id)
        .order_by(Document.id)
        .with_for_update(of=Document)
    ).all()
    file_ids = [
        str(doc.data_source_info_dict.get("upload_file_id") or "")
        for doc, _ in documents
        if doc.data_source_type == DataSourceType.UPLOAD_FILE
    ]
    try:
        files = lock_and_validate_owned_upload_files_in_session(
            session, tenant_id=dataset.tenant_id, upload_file_ids=file_ids
        )
    except UploadFileReferenceNotFoundError as exc:
        raise RagPipelineResourceNotFoundError("Document upload file not found") from exc
    starts = {n["id"] for n in workflow["graph"]["nodes"] if n["data"].get("type") == "datasource"}
    for document, process_rule in documents:
        info = document.data_source_info_dict
        if document.data_source_type == DataSourceType.UPLOAD_FILE:
            node = "1752479895761"
            file = files[str(info["upload_file_id"])]
            datasource_type = DataSourceType.LOCAL_FILE
            source = {
                "real_file_id": file.id,
                "name": file.name,
                "size": file.size,
                "extension": file.extension,
                "mime_type": file.mime_type,
                "url": "",
                "transfer_method": "local_file",
            }
        elif document.data_source_type == DataSourceType.NOTION_IMPORT:
            node = "1752489759475"
            datasource_type = DataSourceType.ONLINE_DOCUMENT
            source = {
                "credential_id": info.get("credential_id"),
                "workspace_id": info.get("notion_workspace_id"),
                "page": {
                    "page_id": info.get("notion_page_id"),
                    "page_name": document.name,
                    "page_icon": info.get("notion_page_icon"),
                    "type": info.get("type"),
                    "last_edited_time": info.get("last_edited_time"),
                    "parent_id": None,
                },
            }
        elif document.data_source_type == DataSourceType.WEBSITE_CRAWL:
            datasource_type = DataSourceType.WEBSITE_CRAWL
            node = WEBSITE_NODES.get(str(info.get("provider")))
            content = info.get("content")
            source = {
                **info,
                "source_url": info.get("url"),
                "content": content if isinstance(content, str) else "",
                "title": document.name,
                "description": "",
            }
            if not isinstance(content, str) or not content.strip():
                # Previews and retries reload this document's stored crawl identity before fetching.
                source["source_document_id"] = document.id
        else:
            raise ValueError(f"Unsupported datasource type for document {document.id}")
        if node is None or node not in starts:
            raise ValueError(f"Document {document.id} has no datasource in the conversion template")
        source.pop(PENDING_UPLOAD_CLEANUP_IDS_KEY, None)
        serialized = json.dumps(source, ensure_ascii=False)
        document.data_source_type = datasource_type
        document.data_source_info = serialized
        if pending := pending_upload_cleanup_ids(info):
            document.data_source_info = json.dumps(
                {**source, PENDING_UPLOAD_CLEANUP_IDS_KEY: pending}, ensure_ascii=False
            )
        if document.doc_metadata and BuiltInField.source in document.doc_metadata:
            document.doc_metadata = {**document.doc_metadata, BuiltInField.source: MetadataDataSource[datasource_type]}
        log = DocumentPipelineExecutionLog(
            document_id=document.id,
            pipeline_id=dataset.pipeline_id,
            datasource_type=document.data_source_type,
            datasource_info=serialized,
            input_data=_converted_processing_inputs(process_rule, defaults),
            created_by=document.created_by,
            datasource_node_id=node,
        )
        log.created_at = document.created_at
        session.add(log)


def _converted_processing_inputs(process_rule: DatasetProcessRule | None, defaults: dict[str, Any]) -> dict[str, Any]:
    """Translate the document's original chunking rule into declared shared inputs for pipeline retry."""
    automatic = DatasetProcessRule.AUTOMATIC_RULES
    if process_rule is None or process_rule.mode == ProcessRuleMode.AUTOMATIC:
        rules = Rule.model_validate(automatic)
    else:
        rules = Rule.model_validate(process_rule.rules_dict or {})
    segmentation = rules.segmentation or Segmentation.model_validate(automatic["segmentation"])
    inputs = dict(defaults)
    inputs.update(
        delimiter=segmentation.separator,
        max_chunk_length=segmentation.max_tokens,
        chunk_overlap=segmentation.chunk_overlap,
    )
    if child := rules.subchunk_segmentation:
        inputs.update(child_delimiter=child.separator, child_max_chunk_length=child.max_tokens)
    if rules.parent_mode:
        inputs["parent_mode"] = rules.parent_mode.replace("-", "_")
    preprocessing = {rule.id: rule.enabled for rule in rules.pre_processing_rules or ()}
    inputs.update(
        replace_consecutive_spaces=preprocessing.get("remove_extra_spaces", False),
        delete_urls_email=preprocessing.get("remove_urls_emails", False),
    )
    return {name: inputs[name] for name in defaults if inputs[name] is not None}


class SQLAlchemyPipelineDraftOwnerRepository(DraftOwnerReader):
    """Resolves a pipeline and its draft workflow inside a workspace."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def require_draft_owner(self, *, workspace_id: str, owner_id: str) -> None:
        with self._session_factory() as session:
            _require_pipeline(session, workspace_id=workspace_id, pipeline_id=owner_id)

    @override
    def find_draft_workflow_id(self, *, workspace_id: str, owner_id: str) -> str | None:
        with self._session_factory() as session:
            pipeline_id = _require_pipeline(session, workspace_id=workspace_id, pipeline_id=owner_id)
            return find_draft_workflow_id(session, tenant_id=workspace_id, owner_id=pipeline_id)


def _require_pipeline(session: Session, *, workspace_id: str, pipeline_id: str) -> str:
    found = session.scalar(select(Pipeline.id).where(Pipeline.id == pipeline_id, Pipeline.tenant_id == workspace_id))
    if found is None:
        raise RagPipelineResourceNotFoundError("Pipeline not found")
    return found
