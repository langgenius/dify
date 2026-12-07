"""Persistence owner for RAG pipeline aggregate state."""

import copy
import json
from typing import override
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session, sessionmaker

from core.helper.name_generator import generate_incremental_name
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.workflow.llm_environment_variable import LLMEnvironmentVariable
from domain.rag_pipeline.dsl import PipelineWorkflowDsl, require_chunk_structure_kept
from domain.rag_pipeline.errors import PipelineDslWorkflowError
from factories import variable_factory
from graphon.variables.exc import VariableError
from graphon.variables.variables import VariableBase
from libs.datetime_utils import naive_utc_now
from models.dataset import Dataset, Pipeline
from models.enums import DatasetRuntimeMode
from models.workflow import Workflow, WorkflowType
from repositories.knowledge.dataset_read_repository import get_or_create_dataset_collection_binding
from repositories.knowledge.pipeline_query_repository import pipeline_dataset_query
from repositories.workflow.draft_variable_repository import find_draft_workflow_id
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.errors.file import UploadFileReferenceNotFoundError
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.knowledge.datasets.contracts import RagPipelineDatasetSettings
from services.rag_pipeline.dsl.contracts import (
    PipelineDslRepository,
    PipelineExportSource,
    PipelineImportWrite,
    PipelineImportWritten,
    WorkflowDependencySource,
)
from services.rag_pipeline.dsl.errors import PipelineExportError, PipelineNotFoundError
from services.workflow.draft_variables.contracts import DraftOwnerReader


def _project_dataset_settings_to_graph(graph: str, dataset: Dataset) -> str:
    graph_data = json.loads(graph)
    nodes = graph_data.get("nodes")
    if not isinstance(nodes, list):
        return graph

    settings: dict[str, object] = {
        "embedding_model": dataset.embedding_model,
        "embedding_model_provider": dataset.embedding_model_provider,
        "retrieval_model": dataset.retrieval_model,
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


class SQLAlchemyPipelineDslRepository(PipelineDslRepository):
    """Pipelines, draft workflows and knowledge bases as DSL import and export see them.

    Every query is scoped by workspace. An import is one transaction: either the pipeline, its draft
    workflow and its knowledge base are all written, or none is.
    """

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def pipeline_exists(self, workspace_id: str, pipeline_id: str) -> bool:
        with self._session_factory() as session:
            return _find_pipeline(session, workspace_id, pipeline_id) is not None

    def save_import(self, write: PipelineImportWrite) -> PipelineImportWritten:
        with self._session_factory.begin() as session:
            target = (
                _find_pipeline(session, write.workspace_id, write.target_pipeline_id)
                if write.target_pipeline_id
                else None
            )
            if target is None and write.target_pipeline_id and write.rules.target_required:
                raise PipelineNotFoundError("Pipeline not found")
            dataset = (
                session.scalar(pipeline_dataset_query(write.workspace_id, target.id)) if target is not None else None
            )
            pipeline = target or _new_pipeline(session, write)
            if target is not None:
                _update_pipeline(target, write)
            _stage_draft_workflow(session, pipeline, write)

            dataset_created = dataset is None
            for settings in write.knowledge_index_settings:
                dataset = _stage_dataset(session, pipeline, dataset, settings, write)
            session.flush()
            if dataset is None:
                raise RuntimeError("An import must carry the settings of at least one Knowledge Index node")
            return PipelineImportWritten(
                pipeline_id=pipeline.id, dataset_id=dataset.id, dataset_created=dataset_created
            )

    def read_export_source(self, workspace_id: str, pipeline_id: str) -> PipelineExportSource:
        with self._session_factory() as session:
            pipeline = _find_pipeline(session, workspace_id, pipeline_id)
            if pipeline is None:
                raise PipelineNotFoundError("Pipeline not found")
            dataset = session.scalar(pipeline_dataset_query(workspace_id, pipeline.id))
            if dataset is None:
                raise PipelineExportError("Missing dataset for rag pipeline")
            workflow = session.scalar(_draft_workflow_query(workspace_id, pipeline.id))
            if workflow is None:
                raise PipelineExportError("Missing draft workflow configuration, please check.")
            return PipelineExportSource(
                name=dataset.name,
                description=pipeline.description,
                icon=dataset.icon_info,
                workflow=workflow.to_dict(include_secret=True),
                dependency_source=WorkflowDependencySource(
                    graph=workflow.graph_dict,
                    llm_environment_models={
                        variable.name: variable.value
                        for variable in workflow.environment_variables
                        if isinstance(variable, LLMEnvironmentVariable)
                    },
                ),
            )


def _draft_workflow_query(workspace_id: str, pipeline_id: str) -> Select[tuple[Workflow]]:
    return select(Workflow).where(
        Workflow.tenant_id == workspace_id,
        Workflow.app_id == pipeline_id,
        Workflow.version == Workflow.VERSION_DRAFT,
    )


def _find_pipeline(session: Session, workspace_id: str, pipeline_id: str) -> Pipeline | None:
    """Return the workspace's pipeline. Text that is not a UUID names no pipeline and is not sent to the database."""
    try:
        UUID(pipeline_id)
    except ValueError:
        return None
    return session.scalar(select(Pipeline).where(Pipeline.id == pipeline_id, Pipeline.tenant_id == workspace_id))


def _new_pipeline(session: Session, write: PipelineImportWrite) -> Pipeline:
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
        pipeline.name = write.metadata.name
    if write.metadata.description is not None:
        pipeline.description = write.metadata.description
    pipeline.updated_by = write.account_id


def _stage_draft_workflow(session: Session, pipeline: Pipeline, write: PipelineImportWrite) -> None:
    """Create or replace the pipeline's draft workflow with the document's.

    The draft row is locked for the rest of the transaction. Raises ``PipelineDslWorkflowError`` when a
    variable is invalid, the graph holds a value JSON cannot store, or the workflow newly references an
    uploaded file the workspace does not own.
    """
    environment_variables, conversation_variables = _build_variables(write.workflow)
    try:
        graph = json.dumps(write.workflow.graph)
    except (TypeError, ValueError) as error:
        raise PipelineDslWorkflowError(str(error)) from error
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
            pipeline.workflow_id = workflow.id
        else:
            previous_payloads = (workflow.graph, workflow._conversation_variables)
            workflow.graph = graph
            workflow.updated_by = write.account_id
            workflow.updated_at = naive_utc_now()
            workflow.environment_variables = environment_variables
            workflow.conversation_variables = conversation_variables
            workflow.rag_pipeline_variables = rag_pipeline_variables
        lock_new_workflow_upload_file_references(
            session,
            tenant_id=pipeline.tenant_id,
            previous_payloads=previous_payloads,
            current_payloads=(workflow.graph, workflow._conversation_variables),
        )
    except (ValidationError, UploadFileReferenceNotFoundError) as error:
        raise PipelineDslWorkflowError(str(error)) from error
    session.flush()


def _build_variables(workflow: PipelineWorkflowDsl) -> tuple[list[VariableBase], list[VariableBase]]:
    try:
        return (
            [variable_factory.build_environment_variable_from_mapping(item) for item in workflow.environment_variables],
            [
                variable_factory.build_conversation_variable_from_mapping(item)
                for item in workflow.conversation_variables
            ],
        )
    except (VariableError, ValidationError) as error:
        raise PipelineDslWorkflowError(str(error)) from error


def _stage_dataset(
    session: Session,
    pipeline: Pipeline,
    dataset: Dataset | None,
    settings: RagPipelineDatasetSettings,
    write: PipelineImportWrite,
) -> Dataset:
    """Create the pipeline's knowledge base, or apply one Knowledge Index node's settings to it.

    What an existing knowledge base takes from the document is stated by the write's rules. Raises
    ``ChunkStructureConflictError`` when they protect a published pipeline's chunk structure.
    """
    rules = write.rules
    if dataset is None:
        name = pipeline.name or rules.fallback_dataset_name
        dataset = Dataset(
            tenant_id=write.workspace_id,
            name=_unique_dataset_name(session, write.workspace_id, name) if rules.number_dataset_name else name,
            description=pipeline.description,
            icon_info=write.icon.stored(),
            indexing_technique=IndexTechniqueType(settings.indexing_technique),
            created_by=write.account_id,
            maintainer=write.account_id,
            retrieval_model=settings.retrieval_model,
            runtime_mode=DatasetRuntimeMode.RAG_PIPELINE,
            chunk_structure=settings.chunk_structure,
        )
    else:
        if rules.keep_published_chunk_structure:
            require_chunk_structure_kept(
                published=pipeline.is_published,
                current=dataset.chunk_structure,
                incoming=settings.chunk_structure,
            )
        if rules.replace_dataset_settings:
            dataset.indexing_technique = IndexTechniqueType(settings.indexing_technique)
            dataset.retrieval_model = settings.retrieval_model
            dataset.runtime_mode = DatasetRuntimeMode.RAG_PIPELINE
            dataset.chunk_structure = settings.chunk_structure

    match IndexTechniqueType(settings.indexing_technique):
        case IndexTechniqueType.HIGH_QUALITY:
            binding = get_or_create_dataset_collection_binding(
                session,
                provider_name=settings.embedding_model_provider or "",
                model_name=settings.embedding_model or "",
            )
            dataset.collection_binding_id = binding.id
            dataset.embedding_model = settings.embedding_model
            dataset.embedding_model_provider = settings.embedding_model_provider
        case IndexTechniqueType.ECONOMY:
            dataset.keyword_number = settings.keyword_number
    if settings.summary_index_setting is not None:
        dataset.summary_index_setting = settings.summary_index_setting
    dataset.pipeline_id = pipeline.id
    session.add(dataset)
    session.flush()
    return dataset


def _unique_dataset_name(session: Session, workspace_id: str, name: str) -> str:
    """Return ``name`` with the lowest numeric suffix no knowledge base of the workspace uses yet."""
    names = session.scalars(select(Dataset.name).where(Dataset.tenant_id == workspace_id)).all()
    return generate_incremental_name(names, name)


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
