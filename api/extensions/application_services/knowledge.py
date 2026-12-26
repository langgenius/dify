"""Composition root for dataset-controller application services."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from time import sleep
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from constants import HIDDEN_VALUE
from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.workflow.nodes.knowledge_index.protocols import IndexProcessorProtocol
from extensions.application_services.data_sources import (
    WebsiteSourceServices,
    build_data_source_credentials,
    build_website_pages_for_worker,
    build_website_stored_sources_for_worker,
)
from extensions.application_services.rag_pipeline import KnowledgePipelineServices, build_knowledge_pipeline_services
from extensions.ext_redis import RedisClientWrapper, redis_client
from libs.helper import generate_text_hash
from models.dataset import Dataset
from models.enums import DataSourceType
from repositories.app.console_repository import ConsoleAppRepository
from repositories.file.upload_file_repository import UploadFileRepository
from repositories.knowledge.api_keys.dataset_api_key_repository import DatasetApiKeyRepository
from repositories.knowledge.datasets.dataset_index_repository import DatasetIndexRepository
from repositories.knowledge.datasets.dataset_read_repository import resolve_vector_binding
from repositories.knowledge.datasets.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.documents.document_repository import SQLAlchemyDocumentRepository
from repositories.knowledge.embedding.embedding_repository import SQLAlchemyEmbeddingCache
from repositories.knowledge.embedding.tidb_binding_repository import SQLAlchemyTidbBindingRepository
from repositories.knowledge.external_repository import SQLAlchemyExternalKnowledgeRepository
from repositories.knowledge.keyword_table_repository import KeywordTableRepository
from repositories.knowledge.metadata_repository import SQLAlchemyMetadataRepository
from repositories.knowledge.retrieval.retrieval_source_repository import SQLAlchemyRetrievalRepository
from repositories.knowledge.segments.dataset_docstore import child_node_ids_for_segments, delete_index_children
from repositories.knowledge.segments.segment_repository import SQLAlchemySegmentRepository
from repositories.knowledge.summary_repository import SQLAlchemySummaryRepository
from repositories.knowledge.unused_dataset_cleanup_repository import UnusedDatasetCleanupRepository
from repositories.knowledge.upgrades.upgrade_repository import SQLAlchemyUpgradeRepository
from repositories.knowledge.upload_file_repository import SQLAlchemyKnowledgeUploadRepository
from repositories.workflow.factory import WorkflowRepositoryFactory
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.api_token_service import ApiTokenCache, get_effective_token_last_used_at
from services.credentials.query import CredentialQuery
from services.data_source.credential_gateway import (
    ActorAwareDatasourceCredentialGateway,
    TrustedStoredDatasourceCredentialGateway,
)
from services.extraction.contracts import DatasourceType
from services.feature_service import FeatureService
from services.file_adapters import build_file_service
from services.file_scan import FileScanService
from services.file_scan.admission import reject_dataset_upload_file
from services.file_service import FileService, UploadFileCreator
from services.knowledge.admission.application import DatasetAdmissionService
from services.knowledge.admission.limits import KnowledgeApiLimitsGateway
from services.knowledge.api_key_service import DatasetApiKeyService
from services.knowledge.dataset_access import DatasetAccessService
from services.knowledge.datasets.adapters import DatasetOperationsAdapter
from services.knowledge.datasets.application import DatasetApplicationService
from services.knowledge.datasets.model_configuration import KnowledgeModelConfigurationGateway
from services.knowledge.datasets.task_gateway import dispatch_dataset_cleanup
from services.knowledge.document_sync import DocumentSyncApplicationService
from services.knowledge.documents.adapters import (
    CeleryDocumentTaskDispatcher,
    DocumentModelConfigurationAdapter,
    DocumentOperationsAdapter,
    DocumentSourceAuthorizationAdapter,
    DocumentUploadAdapter,
    RedisDocumentLifecycleCache,
)
from services.knowledge.documents.application import DatasetDocumentApplicationService
from services.knowledge.documents.creation_adapters import (
    ConfiguredDocumentCreationGateway,
)
from services.knowledge.embedding.cached_embedding import CacheEmbedding
from services.knowledge.embedding.contracts import Embeddings
from services.knowledge.embedding.tidb import TidbBindingService
from services.knowledge.embedding.vector import Vector, VectorRuntime
from services.knowledge.external.adapters import (
    ExternalKnowledgeGateway,
    sync_external_dataset_creator_access,
)
from services.knowledge.external.application import ExternalDatasetRetrievalService, ExternalKnowledgeApplicationService
from services.knowledge.hit_testing.adapters import DatasetHitTestingGateway
from services.knowledge.hit_testing.application import HitTestingApplicationService
from services.knowledge.indexing.adapters.cleanup import cleanup_workspace_plan, delete_dataset_keywords
from services.knowledge.indexing.adapters.estimate import IndexingEstimateAdapter
from services.knowledge.indexing.adapters.execution import IndexingExecutionAdapter, PipelineSummaryIndexDispatcher
from services.knowledge.indexing.adapters.index_processor import DatasetIndexAdapter, IndexProcessor
from services.knowledge.indexing.adapters.index_processor_base import IndexMaintenance
from services.knowledge.indexing.adapters.redis_lock import RedisKnowledgeIndexingLock
from services.knowledge.indexing.adapters.sources import (
    CompositeStoredSourceResolver,
    FileSourceAdapter,
    NotionSourceResolver,
    WebsiteSourceAdapter,
)
from services.knowledge.indexing.contracts import IndexDataset
from services.knowledge.indexing.dataset_update import DatasetIndexUpdateService
from services.knowledge.indexing.estimate import IndexingEstimateApplicationService
from services.knowledge.indexing.execution import DocumentIndexingService
from services.knowledge.indexing.unused_dataset_cleanup import UnusedDatasetCleanupService
from services.knowledge.keyword.extraction import keyword_scores
from services.knowledge.metadata.application import MetadataService
from services.knowledge.retrieval.adapters.post_processing import DocumentReranker
from services.knowledge.retrieval.adapters.search import (
    DatasetCandidateRetriever,
    capture_worker_context,
    record_hits_async,
)
from services.knowledge.retrieval.application import (
    InnerKnowledgeRetrievalService,
    KnowledgeRetrievalApplicationService,
)
from services.knowledge.retrieval.candidate_search import CandidateSearch
from services.knowledge.retrieval.finalization import KnowledgeRetrievalFinalizer
from services.knowledge.retrieval.metadata_filtering import MetadataFilterPlanner
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.knowledge.segments.adapters import (
    CelerySegmentBatchImportDispatcher,
    ModelManagerSegmentGuard,
    RedisSegmentIndexingState,
    SegmentPresentationAdapter,
)
from services.knowledge.segments.application import DatasetSegmentApplicationService
from services.knowledge.segments.indexing import SegmentIndexingGateway
from services.knowledge.summaries.adapters import SummaryIndexAdapter, SummaryVectorGateway
from services.knowledge.summaries.application import SummaryIndexService
from services.knowledge.summaries.contracts import SummaryDataset
from services.knowledge.upgrades.adapters import KnowledgeFSUpgradeModelResolver, enqueue_upgrade_job
from services.knowledge.upgrades.application import KnowledgeUpgradeApplicationService
from services.knowledge_fs.feature_service import get_knowledge_fs_features
from services.rag_pipeline.rag_pipeline_task_proxy import dispatch_pipeline_jobs
from services.rag_pipeline.workflows import RetireWorkflowAgents
from services.rbac.members import MemberService
from services.tag_application_service import TagTargetQuery
from services.vector_space_admission_service import VectorSpaceAdmissionService
from services.workflow_run_agg import WorkflowRunAgg
from tasks.batch_create_segment_to_index_task import batch_create_segment_to_index_task
from tasks.delete_segment_from_index_task import delete_segment_from_index_task
from tasks.disable_segments_from_index_task import disable_segments_from_index_task
from tasks.enable_segments_to_index_task import enable_segments_to_index_task


@dataclass(frozen=True, slots=True)
class KnowledgeServices:
    dataset_index_update: DatasetIndexUpdateService
    unused_dataset_cleanup: Callable[[], UnusedDatasetCleanupService]
    check_rate_limit: Callable[[str], None]
    admission: DatasetAdmissionService
    metadata: MetadataService
    datasets: DatasetApplicationService
    external: ExternalKnowledgeApplicationService
    retrieval: KnowledgeRetriever
    hit_testing: HitTestingApplicationService
    inner_retrieval: InnerKnowledgeRetrievalService
    documents: DatasetDocumentApplicationService
    document_sync: DocumentSyncApplicationService
    indexing_estimates: IndexingEstimateApplicationService
    vectors: VectorRuntime
    summaries: SummaryIndexAdapter
    segment_index: SegmentIndexingGateway
    segments: DatasetSegmentApplicationService
    pipeline_indexer: Callable[[UploadFileCreator], IndexProcessorProtocol]
    pipeline_generator: PipelineGenerator
    pipeline: KnowledgePipelineServices
    upgrades: KnowledgeUpgradeApplicationService


def build_dataset_index_update_service(sessions: sessionmaker[Session]) -> DatasetIndexUpdateService:
    """Bind both dataset workers to the configured database without opening a transaction."""
    return DatasetIndexUpdateService(
        store=DatasetIndexRepository(sessions),
        open_index=partial(DatasetIndexAdapter, maintenance=build_index_maintenance(sessions)),
    )


def build_unused_dataset_cleanup_service(sessions: sessionmaker[Session]) -> UnusedDatasetCleanupService:
    """Bind cleanup to worker storage and preserve the existing order and scope of the two windows."""
    return UnusedDatasetCleanupService(
        store=UnusedDatasetCleanupRepository(sessions),
        open_index=partial(DatasetIndexAdapter, maintenance=build_index_maintenance(sessions)),
        delete_keywords=delete_dataset_keywords,
        workspace_plan=cleanup_workspace_plan,
        all_plans_age=timedelta(days=dify_config.PLAN_SANDBOX_CLEAN_DAY_SETTING),
        sandbox_age=timedelta(days=dify_config.PLAN_PRO_CLEAN_DAY_SETTING),
    )


def build_index_maintenance(
    sessions: sessionmaker[Session], *, embeddings: Embeddings | None = None
) -> IndexMaintenance:
    """Use committed worker inputs and release each read before provider I/O.

    A failed vector delete leaves child rows for retry. Only the subsequent SQL cleanup owns a write transaction.
    """

    def child_ids(dataset: Dataset | IndexDataset, node_ids: Sequence[str]) -> list[str]:
        """Resolve materialized child IDs before deleting their vectors."""
        with sessions() as session:
            return child_node_ids_for_segments(session, dataset, node_ids)

    def delete_children(dataset: Dataset | IndexDataset, node_ids: Sequence[str] | None) -> None:
        """After vector removal, commit the scoped child deletion or leave it retryable."""
        with sessions.begin() as session:
            delete_index_children(session, dataset, node_ids)

    return IndexMaintenance(
        vector=partial(build_index_vector, session=sessions, embeddings=embeddings),
        keywords=KeywordTableRepository(sessions),
        child_node_ids=child_ids,
        delete_children=delete_children,
    )


def prepare_index_vector(
    dataset: Dataset | IndexDataset,
    session: Session,
    *,
    attributes: list[str] | None = None,
    embeddings: Embeddings | None = None,
) -> Callable[[], Vector]:
    """Resolve caller-visible routing, including flushed bindings, without invoking a provider."""
    route, collection = resolve_vector_binding(
        dataset,
        session=session,
        vector_store=dify_config.VECTOR_STORE,
        whitelist_enabled=dify_config.VECTOR_STORE_WHITELIST_ENABLE is True,
    )
    return partial(Vector, dataset, attributes, vector_type=route, collection_name=collection, embeddings=embeddings)


def build_index_vector(
    dataset: Dataset | IndexDataset,
    session: sessionmaker[Session],
    *,
    attributes: list[str] | None = None,
    embeddings: Embeddings | None = None,
) -> Vector:
    """Initialize the provider only after releasing the routing connection."""
    with session() as reader:
        open_vector = prepare_index_vector(dataset, reader, attributes=attributes, embeddings=embeddings)
    return open_vector()


def build_summary_index_adapter(
    new_session: Callable[[], Session], *, runtime: VectorRuntime | None = None
) -> SummaryIndexAdapter:
    """Share one summary store across request and background indexing operations."""
    store = SQLAlchemySummaryRepository(new_session=new_session)

    def service_for(dataset: Dataset | SummaryDataset, factory: Callable[[], Vector]) -> SummaryIndexService:
        return SummaryIndexService(
            store=store,
            vectors=SummaryVectorGateway(dataset, factory),
            new_id=lambda: str(uuid4()),
            text_hash=generate_text_hash,
            sleep=sleep,
        )

    return SummaryIndexAdapter(store=store, service_for=service_for, runtime=runtime)


def build_dataset_api_key_service(
    *, keys: DatasetApiKeyRepository, dataset_access: DatasetAccessService
) -> DatasetApiKeyService:
    return DatasetApiKeyService(
        keys=keys,
        cache=ApiTokenCache,
        access=dataset_access,
        last_used_at=get_effective_token_last_used_at,
        rbac_enabled=lambda: dify_config.RBAC_ENABLED,
    )


def build_knowledge_services(
    *,
    database_client: sessionmaker[Session],
    upgrade_store: SQLAlchemyUpgradeRepository,
    files: FileService,
    dataset_access: DatasetAccessService,
    datasets: SQLAlchemyDatasetRepository,
    documents: SQLAlchemyDocumentRepository,
    keys: DatasetApiKeyRepository,
    actor_credentials: ActorAwareDatasourceCredentialGateway,
    stored_credentials: TrustedStoredDatasourceCredentialGateway,
    credential_queries: CredentialQuery,
    website_sources: WebsiteSourceServices,
    redis: RedisClientWrapper,
    tags: TagTargetQuery,
    rbac_members: MemberService,
    workspaces: WorkspaceRepository,
    subscription_limits: bool,
    retire_workflow_agents: RetireWorkflowAgents,
) -> KnowledgeServices:
    """Build the dataset-controller knowledge use cases."""

    document_uploads = DocumentUploadAdapter(files=files)
    uploads = SQLAlchemyKnowledgeUploadRepository(session_factory=database_client)
    indexing_locks = RedisKnowledgeIndexingLock(redis=redis)
    model_configuration = KnowledgeModelConfigurationGateway()
    document_tasks = CeleryDocumentTaskDispatcher()
    document_models = DocumentModelConfigurationAdapter(models=model_configuration)
    notion_sources = NotionSourceResolver(
        actor_credentials=actor_credentials,
        stored_credentials=stored_credentials,
    )
    file_sources = FileSourceAdapter(uploads=uploads)
    website_source_adapter = WebsiteSourceAdapter(
        claims=website_sources.claims, stored_sources=website_sources.stored_sources
    )
    stored_sources = CompositeStoredSourceResolver(
        adapters={
            DatasourceType.FILE.value: file_sources,
            DatasourceType.NOTION.value: notion_sources,
            DatasourceType.WEBSITE.value: website_source_adapter,
        }
    )
    segments = SQLAlchemySegmentRepository(
        session_factory=database_client,
    )
    vectors = VectorRuntime(
        tidb=TidbBindingService(SQLAlchemyTidbBindingRepository(database_client)),
        embedding=partial(CacheEmbedding, cache=SQLAlchemyEmbeddingCache(database_client)),
        collection_name=datasets.collection_name,
    )
    summaries = build_summary_index_adapter(database_client, runtime=vectors)
    segment_index = SegmentIndexingGateway(
        segments=segments,
        uploads=files,
        redis=redis,
        summaries=summaries,
        delete_task=delete_segment_from_index_task.delay,
        enable_task=enable_segments_to_index_task.delay,
        disable_task=disable_segments_from_index_task.delay,
    )
    external_repository = SQLAlchemyExternalKnowledgeRepository(session_factory=database_client)
    external_gateway = ExternalKnowledgeGateway()
    external_retrieval = ExternalDatasetRetrievalService(repository=external_repository, gateway=external_gateway)
    limits = KnowledgeApiLimitsGateway(
        redis=redis,
        get_features=lambda workspace_id: FeatureService.get_features(workspace_id, exclude_vector_space=True),
        get_vector_space=FeatureService.get_vector_space,
        get_knowledge_rate_limit=FeatureService.get_knowledge_rate_limit,
        rate_limit_logs=datasets,
        subscription_limits=subscription_limits,
    )
    retrieval_repository = SQLAlchemyRetrievalRepository(session_factory=database_client)
    reranker = DocumentReranker(files=retrieval_repository)
    internal_retrieval = DatasetCandidateRetriever(store=retrieval_repository, reranker=reranker)
    retrieval = KnowledgeRetrievalApplicationService(
        record_hits=partial(record_hits_async, retrieval_repository.increment_segment_hit_counts),
        repository=retrieval_repository,
        candidate_search=CandidateSearch(
            keyword_scores=keyword_scores,
            capture_worker_context=capture_worker_context,
            internal_retrieval=internal_retrieval,
            external_retrieval=external_retrieval,
            reranker=reranker,
        ),
        metadata_filters=MetadataFilterPlanner(repository=retrieval_repository),
        finalizer=KnowledgeRetrievalFinalizer(repository=retrieval_repository),
        limits=limits,
    )

    pipeline_generator = PipelineGenerator(
        read_converted_website=partial(
            website_source_adapter.read_converted_page,
            load_source=documents.get_converted_website_source,
            website_pages=website_sources.pages,
        ),
        dispatch=partial(dispatch_pipeline_jobs, files=files),
        run_writer=partial(WorkflowRepositoryFactory.create_workflow_execution_repository, database_client),
        node_writer=partial(
            WorkflowRepositoryFactory.create_workflow_node_execution_repository, database_client, files=files
        ),
        execution_driver=WorkflowRunAgg.run,
        files=files,
        documents=documents,
        credentials=actor_credentials,
        knowledge_retrieval=retrieval,
        summary_index_service=PipelineSummaryIndexDispatcher(),
        file_admission=reject_dataset_upload_file,
    )
    dataset_operations = DatasetOperationsAdapter(
        datasets=datasets,
        tags=tags,
        app_queries=ConsoleAppRepository(session_factory=database_client),
        members=rbac_members,
    )
    external_persistence = external_repository
    external_application = ExternalKnowledgeApplicationService(
        dataset_access=dataset_access,
        repository=external_persistence,
        retrieval=external_gateway,
        queries=datasets,
        dataset_details=dataset_operations,
        sync_creator_access=sync_external_dataset_creator_access,
        api_key_mask=HIDDEN_VALUE,
    )
    dataset_application = DatasetApplicationService(
        dataset_access=dataset_access,
        mutations=datasets,
        models=model_configuration,
        operations=dataset_operations,
        cleanup_dataset=dispatch_dataset_cleanup,
        rbac_enabled=dify_config.RBAC_ENABLED,
        service_api_url=dify_config.SERVICE_API_URL,
        vector_store=dify_config.VECTOR_STORE,
        tidb_fulltext=dify_config.TIDB_VECTOR_ENABLE_FULLTEXT_SEARCH,
    )
    return KnowledgeServices(
        dataset_index_update=build_dataset_index_update_service(database_client),
        unused_dataset_cleanup=partial(build_unused_dataset_cleanup_service, database_client),
        vectors=vectors,
        summaries=summaries,
        check_rate_limit=limits.check_rate_limit,
        inner_retrieval=InnerKnowledgeRetrievalService(
            scope=retrieval_repository,
            retrieval=retrieval,
        ),
        admission=DatasetAdmissionService(
            datasets=datasets,
            keys=keys,
            workspaces=workspaces,
            limits=limits,
        ),
        metadata=MetadataService(
            store=SQLAlchemyMetadataRepository(session_factory=database_client), dataset_access=dataset_access
        ),
        hit_testing=HitTestingApplicationService(
            dataset_access=dataset_access,
            retrieval=DatasetHitTestingGateway(
                internal_retrieval=internal_retrieval,
                datasets=datasets,
                documents=documents,
                segments=segments,
                attachments=retrieval_repository,
                external_retrieval=external_retrieval,
            ),
            queries=datasets,
        ),
        datasets=dataset_application,
        external=external_application,
        retrieval=retrieval,
        documents=DatasetDocumentApplicationService(
            dataset_access=dataset_access,
            datasets=datasets,
            documents=documents,
            operations=DocumentOperationsAdapter(
                documents=documents,
                files=files,
            ),
            uploads=document_uploads,
            source_authorization=DocumentSourceAuthorizationAdapter(
                actor_credentials=actor_credentials,
                website_claims=website_sources.claims,
                website_stored_sources=website_sources.stored_sources,
            ),
            indexing_locks=indexing_locks,
            lifecycle_cache=RedisDocumentLifecycleCache(redis=redis),
            model_configuration=document_models,
            creation=ConfiguredDocumentCreationGateway(models=document_models),
            creator_access=dataset_application,
            tasks=document_tasks,
        ),
        pipeline_indexer=lambda creator: IndexProcessor(
            documents=documents,
            segments=segments,
            admission=VectorSpaceAdmissionService(),
            uploads=UploadFileRepository(session_factory=database_client),
            files=creator,
        ),
        pipeline_generator=pipeline_generator,
        pipeline=build_knowledge_pipeline_services(
            database_client,
            datasets,
            dataset_access,
            model_configuration,
            pipeline_generator,
            actor_credentials,
            redis,
            files,
            retrieval,
            dataset_application.finish_created_dataset,
            rbac_members.dataset_permission_keys,
            credential_queries,
            document_uploads.upload_knowledge_file,
            retire_workflow_agents=retire_workflow_agents,
        ),
        upgrades=KnowledgeUpgradeApplicationService(
            snapshots=upgrade_store,
            visibility=datasets,
            resolve_models=lambda tenant_id: KnowledgeFSUpgradeModelResolver(tenant_id=tenant_id),
            enqueue=partial(enqueue_upgrade_job, upgrade_store),
            dataset_access=dataset_access,
            datasets=dataset_operations,
            rbac_enabled=dify_config.RBAC_ENABLED,
            feature_enabled=lambda: get_knowledge_fs_features().enabled,
        ),
        document_sync=DocumentSyncApplicationService(
            dataset_access=dataset_access,
            documents=documents,
            tasks=document_tasks,
        ),
        indexing_estimates=IndexingEstimateApplicationService(
            dataset_access=dataset_access,
            datasets=datasets,
            documents=documents,
            files=file_sources,
            websites=website_source_adapter,
            stored_sources=stored_sources,
            notion=notion_sources,
            process_rules=datasets,
            runner=IndexingEstimateAdapter(
                datasets=datasets,
                images=UploadFileRepository(session_factory=database_client),
                files=files,
                website=website_sources.pages,
            ),
        ),
        segment_index=segment_index,
        segments=DatasetSegmentApplicationService(
            presenter=SegmentPresentationAdapter(),
            dataset_access=dataset_access,
            scopes=datasets,
            store=segments,
            index=segment_index,
            limits=dify_config,
            text_hash=generate_text_hash,
            uploads=uploads,
            model_guard=ModelManagerSegmentGuard(),
            indexing_state=RedisSegmentIndexingState(redis, locks=indexing_locks),
            batch_dispatcher=CelerySegmentBatchImportDispatcher(delay=batch_create_segment_to_index_task.delay),
            job_id_factory=lambda: str(uuid4()),
        ),
    )


def build_indexing_segment_repository(*, session_factory: sessionmaker[Session]) -> SQLAlchemySegmentRepository:
    """Build the segment store shared by indexing and cleanup tasks."""
    return SQLAlchemySegmentRepository(session_factory=session_factory)


def build_document_indexing_service(
    *,
    session_factory: sessionmaker[Session],
    enforce_vector_space_admission: bool = False,
) -> DocumentIndexingService:
    """Assemble a fresh indexing use case from explicit database dependencies."""
    documents = SQLAlchemyDocumentRepository(session_factory=session_factory)
    segments = build_indexing_segment_repository(session_factory=session_factory)
    uploads = SQLAlchemyKnowledgeUploadRepository(session_factory=session_factory)
    files = build_file_service(session_factory=session_factory)
    credentials = build_data_source_credentials(database_client=session_factory)
    sources = CompositeStoredSourceResolver(
        adapters={
            DataSourceType.UPLOAD_FILE: FileSourceAdapter(uploads=uploads),
            DataSourceType.NOTION_IMPORT: NotionSourceResolver(
                actor_credentials=credentials.actor, stored_credentials=credentials.stored
            ),
            DataSourceType.WEBSITE_CRAWL: WebsiteSourceAdapter(
                stored_sources=build_website_stored_sources_for_worker(database_client=session_factory)
            ),
        }
    )
    return DocumentIndexingService(
        documents=documents,
        segments=segments,
        indexing_locks=RedisKnowledgeIndexingLock(redis=redis_client),
        backend=IndexingExecutionAdapter(
            images=UploadFileRepository(session_factory=session_factory),
            scanner=FileScanService(session_factory),
            admission=VectorSpaceAdmissionService(),
            documents=documents,
            segments=segments,
            sources=sources,
            files=files,
            website=build_website_pages_for_worker(database_client=session_factory),
        ),
        enforce_vector_space_admission=enforce_vector_space_admission,
    )
