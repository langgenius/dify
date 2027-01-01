"""Persistence owner for RAG pipeline aggregate state."""

import copy
import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, override
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import Select, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from core.rag.entities.processing_entities import Rule, Segmentation
from core.rag.index_processor.constant.built_in_field import BuiltInField, MetadataDataSource
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.workflow.llm_environment_variable import LLM_ENVIRONMENT_VARIABLE_VALUE_TYPE
from domain.rag_pipeline.dsl import PipelineIcon, PipelineWorkflowDsl, require_chunk_structure_kept
from domain.rag_pipeline.errors import InvalidPipelineDslError, PipelineDslWorkflowError
from enums.knowledge import ProcessRuleMode
from factories import variable_factory
from graphon.variables.exc import VariableError
from graphon.variables.variables import VariableBase
from libs.datetime_utils import naive_utc_now
from models.dataset import Dataset, DatasetProcessRule, Document, DocumentPipelineExecutionLog, Pipeline
from models.enums import DatasetRuntimeMode, DataSourceType
from models.workflow import Workflow, WorkflowType
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from repositories.knowledge.dataset_read_repository import (
    get_dataset_doc_form,
    get_dataset_for_tenant,
    get_dataset_icon_upload,
    get_or_create_dataset_collection_binding,
)
from repositories.knowledge.dataset_repository import lock_dataset_for_child_write, next_pipeline_dataset_name
from repositories.knowledge.pipeline_query_repository import lock_pipeline_for_write, pipeline_dataset_query
from repositories.workflow.draft_variable_repository import find_draft_workflow_id
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.entities.knowledge_entities.rag_pipeline_entities import RetrievalSetting, default_pipeline_dataset_icon
from services.errors.file import UploadFileReferenceNotFoundError
from services.errors.rag_pipeline import PipelineNotFoundError as UnboundPipelineError
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.dataset_access import DatasetNotFoundError
from services.knowledge.dataset_icon_export import load_dataset_icon_bytes
from services.knowledge.datasets.contracts import DatasetConcurrentUpdateError, RagPipelineDatasetSettings
from services.knowledge.entities.datasets import DatasetIconUpload, portable_icon_info
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.contracts import (
    PENDING_UPLOAD_CLEANUP_IDS_KEY,
    pending_upload_cleanup_ids,
)
from services.rag_pipeline.dsl.contracts import (
    PipelineDslRepository,
    PipelineExportSource,
    PipelineImportWrite,
    PipelineImportWritten,
    WorkflowDependencySource,
)
from services.rag_pipeline.dsl.errors import (
    PipelineExportError,
    PipelineImportCommitUnknownError,
    PipelineNotFoundError,
)
from services.rag_pipeline.entity.workflow import WEBSITE_NODES, TransformSource
from services.workflow.draft_variables.contracts import DraftOwnerReader

_NAME_COLUMN_LENGTH = 255
"""The width of ``pipelines.name`` and ``datasets.name``."""
_DATASET_TEXT_COLUMN_LENGTH = 255
"""The width of the knowledge base's other text columns, which main left to the database to enforce."""
_INTEGER_COLUMN_RANGE = range(-(2**31), 2**31)
"""The range of the knowledge base's integer columns, which main left to the database to enforce."""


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


class SQLAlchemyPipelineDslRepository(PipelineDslRepository):
    """Pipelines, draft workflows and knowledge bases as DSL import and export see them.

    Every query is scoped by workspace. An import is one transaction: either the pipeline, its draft
    workflow and its knowledge base are all written, or none is.
    """

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def pipeline_exists(self, workspace_id: str, pipeline_id: str, *, dataset_id: str | None = None) -> bool:
        with self._session_factory() as session:
            return _find_pipeline(session, workspace_id, pipeline_id, dataset_id=dataset_id) is not None

    def save_import(self, write: PipelineImportWrite) -> PipelineImportWritten:
        """Commit a draft and its dataset under the same locks used by the console editor."""
        with self._session_factory() as session:
            dataset = None
            if write.target_pipeline_id is None:
                pipeline = _new_pipeline(session, write)
            else:
                try:
                    UUID(write.target_pipeline_id)
                    pipeline = lock_pipeline_for_write(
                        session, write.workspace_id, write.target_pipeline_id, write.expected_dataset_id
                    )
                except (ValueError, UnboundPipelineError) as error:
                    raise PipelineNotFoundError("Pipeline not found") from error
                dataset_query = pipeline_dataset_query(write.workspace_id, pipeline.id)
                if write.expected_dataset_id is not None:
                    dataset_query = dataset_query.where(Dataset.id == write.expected_dataset_id)
                dataset = session.scalar(dataset_query)
                _update_pipeline(pipeline, write)

            created = dataset is None
            name = (
                next_pipeline_dataset_name(
                    session, write.workspace_id, write.dataset_name or pipeline.name or "Untitled"
                )
                if created
                else None
            )
            upload_id = _cover_upload_id(write.icon) if created else None
            locked_files = _stage_draft_workflow(session, pipeline, write, upload_id)
            for settings in write.knowledge_index_settings:
                if dataset is not None and pipeline.is_published:
                    require_chunk_structure_kept(
                        published=True, current=dataset.chunk_structure, incoming=settings.chunk_structure
                    )
                else:
                    dataset = _stage_dataset(
                        session,
                        pipeline,
                        dataset,
                        settings,
                        write,
                        name=name,
                        upload_id=upload_id,
                        locked_files=locked_files,
                    )
            if dataset is None:
                raise RuntimeError("An import must carry the settings of at least one Knowledge Index node")
            result = PipelineImportWritten(pipeline_id=pipeline.id, dataset_id=dataset.id, dataset_created=created)
            try:
                session.commit()
            except DBAPIError as error:
                if error.connection_invalidated:
                    raise PipelineImportCommitUnknownError(
                        "Could not determine whether the pipeline import committed"
                    ) from error
                raise
            return result

    def read_export_source(
        self, workspace_id: str, pipeline_id: str, *, include_secret: bool, dataset_id: str | None = None
    ) -> PipelineExportSource:
        with self._session_factory() as session:
            pipeline = _find_pipeline(session, workspace_id, pipeline_id, dataset_id=dataset_id)
            if pipeline is None:
                raise PipelineNotFoundError("Pipeline not found")
            query = pipeline_dataset_query(workspace_id, pipeline.id)
            if dataset_id is not None:
                query = query.where(Dataset.id == dataset_id)
            dataset = session.scalar(query)
            if dataset is None:
                raise PipelineExportError("Missing dataset for rag pipeline")
            workflow = session.scalar(_draft_workflow_query(workspace_id, pipeline.id))
            if workflow is None:
                raise PipelineExportError("Missing draft workflow configuration, please check.")
            icon_upload = get_dataset_icon_upload(dataset, session=session)
            source = pipeline_export_source(
                dataset, workflow, description=pipeline.description, include_secret=include_secret
            )
        if icon_upload is not None:
            source = replace(
                source,
                icon=portable_icon_info(source.icon, icon_upload, load_bytes=load_dataset_icon_bytes),
            )
        return source


def pipeline_export_source(
    dataset: Dataset,
    workflow: Workflow,
    *,
    description: str,
    include_secret: bool,
    icon_upload: DatasetIconUpload | None = None,
) -> PipelineExportSource:
    """Snapshot the admitted draft or published workflow for rendering after its read transaction.

    File-backed icon bytes are inlined when ``icon_upload`` was read in that transaction so
    exported DSL stays portable without persisting preview URLs.
    """
    content = workflow.to_dict(include_secret=include_secret)
    icon = (
        portable_icon_info(dataset.icon_info, icon_upload, load_bytes=load_dataset_icon_bytes)
        if icon_upload is not None
        else dataset.icon_info
    )
    return PipelineExportSource(
        name=dataset.name,
        description=description,
        icon=icon,
        workflow=content,
        dependency_source=WorkflowDependencySource(
            graph=content["graph"],
            llm_environment_models={
                variable["name"]: variable["value"]
                for variable in content["environment_variables"]
                if variable.get("value_type") == LLM_ENVIRONMENT_VARIABLE_VALUE_TYPE
            },
        ),
    )


def _draft_workflow_query(workspace_id: str, pipeline_id: str) -> Select[tuple[Workflow]]:
    return select(Workflow).where(
        Workflow.tenant_id == workspace_id,
        Workflow.app_id == pipeline_id,
        Workflow.version == Workflow.VERSION_DRAFT,
    )


def _find_pipeline(session: Session, workspace_id: str, pipeline_id: str, *, dataset_id: str | None) -> Pipeline | None:
    """Return the workspace's pipeline. Text that is not a UUID names no pipeline and is not sent to the database."""
    try:
        UUID(pipeline_id)
    except ValueError:
        return None
    query = select(Pipeline).where(Pipeline.id == pipeline_id, Pipeline.tenant_id == workspace_id)
    if dataset_id is not None:
        query = query.where(pipeline_dataset_query(workspace_id, pipeline_id).where(Dataset.id == dataset_id).exists())
    return session.scalar(query)


def _new_pipeline(session: Session, write: PipelineImportWrite) -> Pipeline:
    _require_name_fits(write.metadata.name or "", of="pipeline")
    pipeline = Pipeline(
        tenant_id=write.workspace_id,
        name=write.metadata.name or "",
        description=write.metadata.description or "",
        created_by=write.account_id,
        updated_by=write.account_id,
    )
    pipeline.id = str(uuid4())
    session.add(pipeline)
    session.flush()
    return pipeline


def _update_pipeline(pipeline: Pipeline, write: PipelineImportWrite) -> None:
    """Take the name and description the document gives. A field it does not give keeps its value."""
    if write.metadata.name is not None:
        _require_name_fits(write.metadata.name, of="pipeline")
        pipeline.name = write.metadata.name
    if write.metadata.description is not None:
        pipeline.description = write.metadata.description
    pipeline.updated_by = write.account_id


def _stage_draft_workflow(
    session: Session, pipeline: Pipeline, write: PipelineImportWrite, upload_id: str | None
) -> set[str]:
    """Create or replace the pipeline's draft workflow with the document's.

    The draft row is locked for the rest of the transaction. Raises ``PipelineDslWorkflowError`` when a
    variable is invalid, the graph or a conversation variable holds a value JSON cannot store, or the
    workflow newly references an uploaded file the workspace does not own.
    """
    environment_variables, conversation_variables = _build_variables(write.workflow)
    graph = _json(write.workflow.graph)
    # The conversation variable setter stores the same mapping; a value JSON cannot store fails it here.
    _json({variable.name: variable.model_dump() for variable in conversation_variables})
    rag_pipeline_variables = list(write.workflow.rag_pipeline_variables)
    workflow = session.scalar(_draft_workflow_query(pipeline.tenant_id, pipeline.id).limit(1).with_for_update())
    try:
        if workflow is None:
            previous_payloads: tuple[object, ...] = ()
            workflow = Workflow(
                tenant_id=pipeline.tenant_id,
                app_id=pipeline.id,
                _features="{}",
                type=WorkflowType.RAG_PIPELINE,
                version=Workflow.VERSION_DRAFT,
                graph=graph,
                created_by=write.account_id,
                _environment_variables=environment_variables,
                _conversation_variables=conversation_variables,
                _rag_pipeline_variables=rag_pipeline_variables,
            )
            session.add(workflow)
            session.flush()
            if not pipeline.is_published:
                pipeline.workflow_id = workflow.id
        else:
            previous_payloads = (workflow.graph, workflow._conversation_variables)
            workflow.graph = graph
            workflow.updated_by = write.account_id
            workflow.updated_at = naive_utc_now()
            workflow.environment_variables = environment_variables
            workflow.conversation_variables = conversation_variables
            workflow.rag_pipeline_variables = rag_pipeline_variables
        locked_files = lock_new_workflow_upload_file_references(
            session,
            tenant_id=pipeline.tenant_id,
            previous_payloads=previous_payloads,
            optional_upload_file_ids=(upload_id,) if upload_id else (),
            current_payloads=(workflow.graph, workflow._conversation_variables),
        )
    except (ValidationError, UploadFileReferenceNotFoundError) as error:
        raise PipelineDslWorkflowError(str(error)) from error
    session.flush()
    return locked_files


def _build_variables(workflow: PipelineWorkflowDsl) -> tuple[list[VariableBase], list[VariableBase]]:
    try:
        environment_variables = [
            variable_factory.build_environment_variable_from_mapping(item) for item in workflow.environment_variables
        ]
        conversation_variables = [
            variable_factory.build_conversation_variable_from_mapping(item) for item in workflow.conversation_variables
        ]
    except (VariableError, ValidationError, TypeError) as error:
        # The factory measures a variable's description with len(), so a description that is not text, such
        # as null or a number, fails with a TypeError; main reported its text as a failed import.
        raise PipelineDslWorkflowError(str(error)) from error
    # The workflow's environment variable setter refuses the same with a bare ValueError.
    if not all(variable.id for variable in environment_variables):
        raise PipelineDslWorkflowError("environment variable require a unique id")
    return environment_variables, conversation_variables


def _json(
    value: object,
    *,
    refusal: type[InvalidPipelineDslError | PipelineDslWorkflowError] = PipelineDslWorkflowError,
    part: str | None = None,
) -> str:
    """Serialize a part as its JSON column stores it. JSON refuses values YAML can hold, such as dates.

    Main left the refusal to the column, which failed the import with the serializer's text.
    """
    try:
        return json.dumps(value)
    except (TypeError, ValueError) as error:
        raise refusal(f"Invalid {part}: {error}" if part else str(error)) from error


def _require_fits(field: str, value: str | None) -> None:
    """Refuse a Knowledge Index setting longer than its knowledge base column stores."""
    if value is not None and len(value) > _DATASET_TEXT_COLUMN_LENGTH:
        raise PipelineDslWorkflowError(
            f"Invalid knowledge index node: {field} must be at most {_DATASET_TEXT_COLUMN_LENGTH} characters"
        )


def _require_name_fits(name: str, *, of: str) -> None:
    """Refuse a name longer than its column stores. Main left that to the database, which failed the import."""
    if len(name) > _NAME_COLUMN_LENGTH:
        raise InvalidPipelineDslError(
            f"Invalid rag_pipeline.name in YAML content: the {of} name must be at most {_NAME_COLUMN_LENGTH} characters"
        )


def _stage_dataset(
    session: Session,
    pipeline: Pipeline,
    dataset: Dataset | None,
    settings: RagPipelineDatasetSettings,
    write: PipelineImportWrite,
    *,
    name: str | None,
    upload_id: str | None,
    locked_files: set[str],
) -> Dataset:
    """Stage one node for a new or unpublished dataset. Creation and confirmed overwrites apply its full settings."""
    configure_index = dataset is None or write.replace_dataset_settings
    if dataset is None:
        assert name is not None
        _require_name_fits(name, of="knowledge base")
        icon = _dataset_icon(write, upload_id, locked_files)
        _json(icon, refusal=InvalidPipelineDslError, part="rag_pipeline icon")
        dataset = Dataset(
            tenant_id=write.workspace_id,
            name=name,
            description=pipeline.description,
            icon_info=icon,
            created_by=write.account_id,
            maintainer=write.account_id,
        )
    if configure_index:
        _require_fits("chunk_structure", settings.chunk_structure)
        dataset.indexing_technique = IndexTechniqueType(settings.indexing_technique)
        dataset.retrieval_model = settings.retrieval_model
        dataset.runtime_mode = DatasetRuntimeMode.RAG_PIPELINE
        dataset.chunk_structure = settings.chunk_structure

    match IndexTechniqueType(settings.indexing_technique):
        case IndexTechniqueType.HIGH_QUALITY:
            _require_fits("embedding_model_provider", settings.embedding_model_provider)
            _require_fits("embedding_model", settings.embedding_model)
            binding = get_or_create_dataset_collection_binding(
                session,
                provider_name=settings.embedding_model_provider or "",
                model_name=settings.embedding_model or "",
            )
            dataset.collection_binding_id = binding.id
            dataset.embedding_model = settings.embedding_model
            dataset.embedding_model_provider = settings.embedding_model_provider
        case IndexTechniqueType.ECONOMY:
            if settings.keyword_number is not None and settings.keyword_number not in _INTEGER_COLUMN_RANGE:
                raise PipelineDslWorkflowError("Invalid knowledge index node: keyword_number is out of range")
            dataset.keyword_number = settings.keyword_number
    if settings.summary_index_setting is not None:
        _json(settings.summary_index_setting, part="knowledge index node summary_index_setting")
        dataset.summary_index_setting = settings.summary_index_setting
    dataset.pipeline_id = pipeline.id
    session.add(dataset)
    session.flush()
    return dataset


def _cover_upload_id(icon: PipelineIcon) -> str | None:
    if icon.icon_type == "image" and isinstance(icon.icon, str):
        try:
            return str(UUID(icon.icon))
        except ValueError:
            return None
    return None


def _dataset_icon(write: PipelineImportWrite, upload_id: str | None, locked_files: set[str]) -> dict[str, object]:
    """Bind a local cover only when locked alongside the workflow's file references."""
    icon = write.icon.stored()
    if write.icon.icon_type != "image":
        return icon
    if upload_id and upload_id in locked_files:
        return {**icon, "icon": upload_id}
    if isinstance(write.icon.icon_url, str) and write.icon.icon_url.startswith("data:image/"):
        return {**icon, "icon": ""}
    if write.selected_icon:
        raise PipelineDslWorkflowError(str(UploadFileReferenceNotFoundError([str(write.icon.icon or "")])))
    return default_pipeline_dataset_icon().model_dump()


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
