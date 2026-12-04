"""Composition root for the RAG pipeline application services."""

from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import get_session_maker
from extensions.ext_redis import RedisClientWrapper
from repositories.knowledge.dataset_repository import SQLAlchemyRagPipelineDatasetUpdates
from repositories.knowledge.pipeline_dsl_import_store import RedisPipelineDslImportStore
from repositories.knowledge.rag_pipeline_repository import SQLAlchemyPipelineDslRepository
from services.knowledge.datasets.task_gateway import dispatch_dataset_index_update_after_commit
from services.plugin.dependencies_analysis import DependenciesAnalysisService
from services.rag_pipeline.dsl.exporting import PipelineDslExportService
from services.rag_pipeline.dsl.importing import PipelineDslImportService
from services.rag_pipeline.dsl_adapters import (
    KnowledgeConfigurationSettingsReader,
    PluginPipelineDependencies,
    RemoteDslSourceFetcher,
    sync_pipeline_dataset_creator_access,
)
from services.rag_pipeline.rag_pipeline import RagPipelineService
from services.workflow.dsl_import import fetch_yaml_url


@dataclass(frozen=True, slots=True)
class PipelineDslServices:
    importing: PipelineDslImportService
    exporting: PipelineDslExportService


def build_pipeline_dsl_services(
    *, database_client: sessionmaker[Session], redis: RedisClientWrapper
) -> PipelineDslServices:
    pipelines = SQLAlchemyPipelineDslRepository(session_factory=database_client)
    import_store = RedisPipelineDslImportStore(redis=redis)
    dependencies = PluginPipelineDependencies(
        records=import_store,
        find_missing=DependenciesAnalysisService.get_leaked_dependencies,
        resolve=DependenciesAnalysisService.generate_dependencies,
    )
    return PipelineDslServices(
        importing=PipelineDslImportService(
            pipelines=pipelines,
            pending_imports=import_store,
            dependencies=dependencies,
            knowledge_index_settings=KnowledgeConfigurationSettingsReader(),
            sources=RemoteDslSourceFetcher(fetch_yaml_url=fetch_yaml_url),
            grant_creator_access=sync_pipeline_dataset_creator_access,
        ),
        exporting=PipelineDslExportService(pipelines=pipelines, dependencies=dependencies),
    )


def build_rag_pipeline_service(
    *,
    session: Session,
    database_client: sessionmaker[Session] | None = None,
) -> RagPipelineService:
    session_factory = database_client or get_session_maker()
    return RagPipelineService(
        session,
        session_maker=session_factory,
        datasets=SQLAlchemyRagPipelineDatasetUpdates(
            session_factory=session_factory,
            index_update_after_commit=dispatch_dataset_index_update_after_commit,
        ),
    )
