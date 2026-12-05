"""Compose RAG console use cases and adapters for the shared pipeline runtime."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.plugin.impl.agent import PluginAgentClient
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.impl.plugin import PluginInstaller
from core.plugin.impl.tool import PluginToolManager
from extensions.ext_redis import RedisClientWrapper
from machinery.context import RequestContext
from models import Account
from models.workflow import WorkflowNodeExecutionTriggeredFrom
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.data_source.credential_repository import SQLAlchemyDatasourceCredentialRepository
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.pipeline_query_repository import recommended_plugin_ids
from repositories.knowledge.pipeline_run_queries import PipelineRunQueries
from repositories.knowledge.pipeline_template_repository import BuiltInTemplateRepository, WorkspaceTemplateRepository
from repositories.knowledge.pipeline_workflow_versions import PipelineWorkflowVersionRepository
from repositories.knowledge.rag_pipeline_repository import DatasetPipelineConversionRepository
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.agent.retirement_service import WorkflowAgentRetirementService
from services.app_task_service import AppTaskControlService
from services.credentials.query import CredentialQuery
from services.data_source.credential_gateway import ActorAwareDatasourceCredentialGateway
from services.file_service import FileService
from services.knowledge.dataset_access import DatasetAccess
from services.knowledge.datasets.application import DatasetModelConfigurationGateway
from services.knowledge.entities.datasets import DatasetDetailRecord
from services.knowledge.indexing.contracts import StoredSource
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.rag_pipeline.adapters.dsl import ConsolePipelineDsl
from services.rag_pipeline.adapters.execution import PipelineExecutionGateway
from services.rag_pipeline.adapters.marketplace import (
    can_install_pipeline_plugins,
    fetch_plugin_manifests,
    provision_pipeline_plugins,
)
from services.rag_pipeline.adapters.node_engine import PipelineNodeEngine
from services.rag_pipeline.adapters.templates import PluginParameterDeclarations, prepare_template
from services.rag_pipeline.dataset_api import DatasetPipelineApiService, PipelineFileUpload
from services.rag_pipeline.datasets import PipelineDatasetCreation
from services.rag_pipeline.pipeline_template.application import PipelineTemplateCatalog, PipelineTemplates
from services.rag_pipeline.pipeline_template.built_in.built_in_retrieval import BuiltInPipelineTemplateRetrieval
from services.rag_pipeline.pipeline_template.pipeline_template_type import PipelineTemplateType
from services.rag_pipeline.pipeline_template.remote.remote_retrieval import RemotePipelineTemplateRetrieval
from services.rag_pipeline.rag_pipeline import RagPipelineService
from services.rag_pipeline.rag_pipeline_manage_service import RagPipelineManageService
from services.rag_pipeline.rag_pipeline_transform_service import RagPipelineTransformService
from services.rag_pipeline.runs import PipelineRuns
from services.rag_pipeline.workflows import PipelineWorkflows
from services.tools.builtin_tools_manage_service import BuiltinToolManageService


def build_rag_pipeline_service(*, session: Session) -> RagPipelineService:
    return RagPipelineService(session)


def build_pipeline_node_engine(
    sessions: sessionmaker[Session],
    files: FileService,
    nodes: DifyAPIWorkflowNodeExecutionRepository,
    retrieval: KnowledgeRetriever,
    session: Session,
) -> PipelineNodeEngine:
    def writer(tenant_id: str, account: Account, app_id: str):
        return WorkflowRepositoryFactory.create_workflow_node_execution_repository(
            sessions, tenant_id, account, app_id, WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP, files=files
        )

    return PipelineNodeEngine(session, sessions=sessions, files=files, nodes=nodes, writer=writer, retrieval=retrieval)


@dataclass(frozen=True, slots=True)
class KnowledgePipelineServices:
    templates: PipelineTemplates
    datasets: PipelineDatasetCreation
    dsl: ConsolePipelineDsl
    workflows: PipelineWorkflows
    runs: PipelineRuns
    dataset_api: DatasetPipelineApiService
    catalog: RagPipelineManageService
    transform: RagPipelineTransformService


def build_knowledge_pipeline_services(
    sessions: sessionmaker[Session],
    datasets: SQLAlchemyDatasetRepository,
    access: DatasetAccess,
    models: DatasetModelConfigurationGateway,
    generator: PipelineGenerator,
    resolver: ActorAwareDatasourceCredentialGateway,
    redis: RedisClientWrapper,
    files: FileService,
    retrieval: KnowledgeRetriever,
    read_page: Callable[[StoredSource], str],
    finish_created_dataset: Callable[[RequestContext, str], DatasetDetailRecord],
    permission_keys: Callable[[RequestContext, str], list[str]],
    credential_queries: CredentialQuery,
    upload_file: PipelineFileUpload,
) -> KnowledgePipelineServices:
    """Share workflow storage and execution across console and dataset API use cases."""
    credentials = SQLAlchemyDatasourceCredentialRepository(session_factory=sessions)
    nodes = WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(sessions)
    engine = PipelineExecutionGateway(
        sessions,
        generator,
        partial(build_pipeline_node_engine, sessions, files, nodes, retrieval),
        resolver,
        AppTaskControlService(redis_client=redis),
    )
    datasources = PluginDatasourceManager()
    parameters = PluginParameterDeclarations(
        datasources.fetch_datasource_provider,
        PluginToolManager().fetch_tool_provider,
        PluginAgentClient().fetch_agent_strategy_provider,
    )
    dsl = ConsolePipelineDsl(sessions, redis, finish_created_dataset, parameters.for_workspace)
    workspace_templates = WorkspaceTemplateRepository(sessions)
    bundled_templates = BuiltInPipelineTemplateRetrieval()
    database_catalog = BuiltInTemplateRepository(sessions)
    catalogs: dict[PipelineTemplateType, PipelineTemplateCatalog] = {
        PipelineTemplateType.BUILTIN: bundled_templates,
        PipelineTemplateType.DATABASE: database_catalog,
        PipelineTemplateType.CUSTOMIZED: workspace_templates,
        PipelineTemplateType.REMOTE: RemotePipelineTemplateRetrieval(
            dify_config.HOSTED_FETCH_PIPELINE_TEMPLATES_REMOTE_DOMAIN, database_catalog
        ),
    }

    def public_catalog() -> PipelineTemplateCatalog:
        return catalogs[PipelineTemplateType(dify_config.HOSTED_FETCH_PIPELINE_TEMPLATES_MODE)]

    versions = PipelineWorkflowVersionRepository(sessions, datasets)
    return KnowledgePipelineServices(
        dataset_api=DatasetPipelineApiService(
            binding=datasets.require_dataset_pipeline_id,
            versions=versions,
            execution=engine,
            credentials=credential_queries,
            upload_file=upload_file,
        ),
        datasets=PipelineDatasetCreation(datasets, dsl, finish_created_dataset, permission_keys),
        templates=PipelineTemplates(
            workspace=workspace_templates,
            public_catalog=public_catalog,
            bundled=bundled_templates,
            prepare=partial(prepare_template, sessions=sessions, parameters=parameters),
            parameters=parameters.for_workspace,
        ),
        dsl=dsl,
        workflows=PipelineWorkflows(
            versions,
            datasets,
            access,
            models,
            WorkflowAgentRetirementService.retire_unowned,
        ),
        runs=PipelineRuns(
            engine,
            PipelineRunQueries(sessions, WorkflowRepositoryFactory.create_api_workflow_run_repository(sessions), nodes),
        ),
        catalog=RagPipelineManageService(
            datasources.fetch_datasource_providers,
            credentials,
            partial(recommended_plugin_ids, sessions=sessions),
            BuiltinToolManageService.list_builtin_tools,
            fetch_plugin_manifests,
        ),
        transform=RagPipelineTransformService(
            DatasetPipelineConversionRepository(sessions),
            access,
            partial(
                provision_pipeline_plugins,
                installer=PluginInstaller(),
                can_install=partial(can_install_pipeline_plugins, sessions=sessions),
            ),
            read_page,
        ),
    )
