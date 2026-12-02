"""Shared dataset dependencies for knowledge and data-source use cases."""

from dataclasses import dataclass
from functools import partial

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.rag.index_processor.index_processor import IndexProcessor
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.rag_pipeline_repository import SQLAlchemyRagPipelineDatasetProjectionWriter
from services.api_token_service import ApiTokenCache
from services.file_service import UploadFileCreator
from services.knowledge.dataset_access import DatasetAccessService, WorkspaceRoleReader
from services.knowledge.datasets.task_gateway import dispatch_dataset_index_update_after_commit
from services.knowledge.indexing.adapters.cleanup import replace_pipeline_document_indexes
from services.knowledge.indexing.locks import KnowledgeIndexingLease


def build_pipeline_index_processor(
    *, files: UploadFileCreator | None = None, lease: KnowledgeIndexingLease | None = None
) -> IndexProcessor:
    return IndexProcessor(files=files, lease=lease, replace_indexes=replace_pipeline_document_indexes)


@dataclass(frozen=True, slots=True)
class DatasetDependencies:
    datasets: SQLAlchemyDatasetRepository
    documents: SQLAlchemyDocumentRepository
    access: DatasetAccessService


def build_dataset_dependencies(
    *, database_client: sessionmaker[Session], workspace_roles: WorkspaceRoleReader
) -> DatasetDependencies:
    datasets = SQLAlchemyDatasetRepository(
        session_factory=database_client,
        revoke_keys_after_commit=partial(ApiTokenCache.delete_after_commit, scope="dataset"),
        rag_pipeline_projection_writer=SQLAlchemyRagPipelineDatasetProjectionWriter(),
        index_update_after_commit=dispatch_dataset_index_update_after_commit,
    )
    return DatasetDependencies(
        datasets=datasets,
        documents=SQLAlchemyDocumentRepository(session_factory=database_client),
        access=DatasetAccessService(
            datasets=datasets,
            workspace_roles=workspace_roles,
            legacy_permissions_enabled=not dify_config.RBAC_ENABLED,
        ),
    )
