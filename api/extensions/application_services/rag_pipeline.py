"""Composition root for the RAG pipeline application services."""

from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import get_session_maker
from extensions.ext_redis import RedisClientWrapper
from repositories.knowledge.dataset_repository import SQLAlchemyRagPipelineDatasetUpdates
from repositories.knowledge.pipeline_dsl_import_store import RedisPipelineDslImportStore
from repositories.knowledge.rag_pipeline_repository import SQLAlchemyPipelineDslRepository
from services.dsl_source import fetch_yaml_url
from services.knowledge.datasets.task_gateway import dispatch_dataset_index_update_after_commit
from services.plugin.dependencies_analysis import DependenciesAnalysisService
from services.rag_pipeline.dataset_from_dsl import PipelineDatasetFromDslService
from services.rag_pipeline.dsl.adapters import (
    KnowledgeConfigurationSettingsReader,
    PluginPipelineDependencies,
    RemoteDslSourceFetcher,
    restrict_pipeline_dataset_to_creator,
    sync_pipeline_dataset_creator_access,
)
from services.rag_pipeline.dsl.exporting import PipelineDslExportService
from services.rag_pipeline.dsl.importing import PipelineDslImportService
from services.rag_pipeline.rag_pipeline import PipelineDslExporter, RagPipelineService


@dataclass(frozen=True, slots=True)
class PipelineDslServices:
    importing: PipelineDslImportService
    exporting: PipelineDslExportService
    dataset_creation: PipelineDatasetFromDslService
    template_dsl: PipelineDslExporter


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
    importing = PipelineDslImportService(
        pipelines=pipelines,
        pending_imports=import_store,
        dependencies=dependencies,
        knowledge_index_settings=KnowledgeConfigurationSettingsReader(),
        sources=RemoteDslSourceFetcher(fetch_yaml_url=fetch_yaml_url),
        grant_creator_access=sync_pipeline_dataset_creator_access,
    )
    exporting = PipelineDslExportService(pipelines=pipelines, dependencies=dependencies)
    return PipelineDslServices(
        importing=importing,
        exporting=exporting,
        dataset_creation=PipelineDatasetFromDslService(
            importer=importing, restrict_to_creator=restrict_pipeline_dataset_to_creator
        ),
        template_dsl=exporting,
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
