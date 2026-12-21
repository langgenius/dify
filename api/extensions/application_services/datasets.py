"""Shared dataset dependencies for knowledge and data-source use cases."""

from dataclasses import dataclass
from functools import partial

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from repositories.knowledge.api_keys.dataset_api_key_repository import DatasetApiKeyRepository
from repositories.knowledge.datasets.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.documents.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.rag_pipeline.rag_pipeline_repository import SQLAlchemyRagPipelineDatasetProjectionWriter
from services.api_token_service import ApiTokenCache
from services.knowledge.dataset_access import DatasetAccessService, WorkspaceRoleReader
from services.knowledge.datasets.task_gateway import dispatch_dataset_index_update


@dataclass(frozen=True, slots=True)
class DatasetDependencies:
    datasets: SQLAlchemyDatasetRepository
    documents: SQLAlchemyDocumentRepository
    keys: DatasetApiKeyRepository
    access: DatasetAccessService


def build_dataset_repository(database_client: sessionmaker[Session]) -> SQLAlchemyDatasetRepository:
    """Bind request and worker dataset operations to the supplied session factory without opening a session."""
    return SQLAlchemyDatasetRepository(
        session_factory=database_client,
        revoke_keys_after_commit=partial(ApiTokenCache.delete_after_commit, scope="dataset"),
        rag_pipeline_projection_writer=SQLAlchemyRagPipelineDatasetProjectionWriter(),
        dispatch_index=dispatch_dataset_index_update,
    )


def build_dataset_dependencies(
    *, database_client: sessionmaker[Session], workspace_roles: WorkspaceRoleReader
) -> DatasetDependencies:
    datasets = build_dataset_repository(database_client)
    return DatasetDependencies(
        datasets=datasets,
        keys=DatasetApiKeyRepository(session_factory=database_client),
        documents=SQLAlchemyDocumentRepository(session_factory=database_client),
        access=DatasetAccessService(
            datasets=datasets,
            workspace_roles=workspace_roles,
            legacy_permissions_enabled=not dify_config.RBAC_ENABLED,
        ),
    )
