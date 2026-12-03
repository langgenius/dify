import json
import logging
import time
from collections.abc import Callable, Generator, Mapping
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from configs import dify_config
from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.datasource.datasource_manager import DatasourceManager
from core.datasource.entities.datasource_entities import (
    DatasourceProviderType,
    OnlineDocumentPagesMessage,
    OnlineDriveBrowseFilesRequest,
    OnlineDriveBrowseFilesResponse,
    WebsiteCrawlMessage,
)
from core.datasource.online_document.online_document_plugin import OnlineDocumentDatasourcePlugin
from core.datasource.online_drive.online_drive_plugin import OnlineDriveDatasourcePlugin
from core.datasource.website_crawl.website_crawl_plugin import WebsiteCrawlDatasourcePlugin
from core.rag.entities import DatasourceCompletedEvent, DatasourceErrorEvent, DatasourceProcessingEvent
from domain.workflow.datasource_parameters import datasource_variable_names, resolve_datasource_parameters
from libs.login import resolve_account_fallback, resolve_tenant_id_fallback
from models import Account
from models.dataset import (  # type: ignore
    Dataset,
    Document,
    Pipeline,
    PipelineCustomizedTemplate,
)
from models.model import EndUser
from models.workflow import (
    Workflow,
)
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from repositories.knowledge.document_repository import latest_document_execution_log
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow
from services.credentials.query import CredentialQuery
from services.data_source.provider_service import DatasourceProviderService
from services.entities.knowledge_entities.rag_pipeline_entities import (
    PipelineTemplateInfoEntity,
)
from services.errors.rag_pipeline import RagPipelineResourceNotFoundError
from services.file_reference_parser import added_trusted_upload_file_ids, trusted_upload_file_ids
from services.rag_pipeline.pipeline_template.pipeline_template_factory import PipelineTemplateRetrievalFactory
from services.rag_pipeline.rag_pipeline_dsl_service import RagPipelineDslService

logger = logging.getLogger(__name__)


class RagPipelineService:
    _session: Session

    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def get_pipeline_by_id(pipeline_id: str, tenant_id: str, *, session: Session) -> Pipeline | None:
        return session.scalar(
            select(Pipeline).where(Pipeline.id == pipeline_id, Pipeline.tenant_id == tenant_id).limit(1)
        )

    @classmethod
    def get_pipeline_templates(
        cls,
        type: str = "built-in",
        language: str = "en-US",
        current_tenant_id: str | None = None,
        *,
        session: Session,
    ) -> dict[str, Any]:
        if type == "built-in":
            mode = dify_config.HOSTED_FETCH_PIPELINE_TEMPLATES_MODE
            retrieval_instance = PipelineTemplateRetrievalFactory.get_pipeline_template_factory(mode)()
            result = retrieval_instance.get_pipeline_templates(language, current_tenant_id, session=session)
            if not result.get("pipeline_templates") and language != "en-US":
                template_retrieval = PipelineTemplateRetrievalFactory.get_built_in_pipeline_template_retrieval()
                result = template_retrieval.fetch_pipeline_templates_from_builtin("en-US")
            return result
        else:
            mode = "customized"
            retrieval_instance = PipelineTemplateRetrievalFactory.get_pipeline_template_factory(mode)()
            result = retrieval_instance.get_pipeline_templates(language, current_tenant_id, session=session)
            return result

    @classmethod
    def get_pipeline_template_detail(
        cls,
        template_id: str,
        current_tenant_id: str,
        type: str = "built-in",
        *,
        session: Session,
    ) -> dict[str, Any] | None:
        """
        Get pipeline template detail.

        :param template_id: template id
        :param type: template type, "built-in" or "customized"
        :return: template detail dict, or None if not found
        """
        if type == "built-in":
            mode = dify_config.HOSTED_FETCH_PIPELINE_TEMPLATES_MODE
            retrieval_instance = PipelineTemplateRetrievalFactory.get_pipeline_template_factory(mode)()
            built_in_result: dict[str, Any] | None = retrieval_instance.get_pipeline_template_detail(
                template_id, current_tenant_id, session=session
            )
            if built_in_result is None:
                logger.warning(
                    "pipeline template retrieval returned empty result, template_id: %s, mode: %s",
                    template_id,
                    mode,
                )
            return built_in_result
        else:
            mode = "customized"
            retrieval_instance = PipelineTemplateRetrievalFactory.get_pipeline_template_factory(mode)()
            customized_result: dict[str, Any] | None = retrieval_instance.get_pipeline_template_detail(
                template_id, current_tenant_id, session=session
            )
            return customized_result

    @staticmethod
    def get_customized_pipeline_template_yaml(template_id: str, current_tenant_id: str, *, session: Session) -> str:
        yaml_content = session.scalar(
            select(PipelineCustomizedTemplate.yaml_content).where(
                PipelineCustomizedTemplate.id == template_id,
                PipelineCustomizedTemplate.tenant_id == current_tenant_id,
            )
        )
        if yaml_content is None:
            raise RagPipelineResourceNotFoundError("Customized pipeline template not found.")
        return yaml_content

    @classmethod
    def update_customized_pipeline_template(
        cls,
        template_id: str,
        template_info: PipelineTemplateInfoEntity,
        current_user: Account | None = None,
        current_tenant_id: str | None = None,
        *,
        session: Session,
    ):
        """
        Update pipeline template.
        :param template_id: template id
        :param template_info: template info
        """
        current_user, current_tenant_id = resolve_account_fallback(current_user, current_tenant_id)
        customized_template: PipelineCustomizedTemplate | None = session.scalar(
            select(PipelineCustomizedTemplate)
            .where(
                PipelineCustomizedTemplate.id == template_id,
                PipelineCustomizedTemplate.tenant_id == current_tenant_id,
            )
            .with_for_update()
            .limit(1)
        )
        if not customized_template:
            raise ValueError("Customized pipeline template not found.")
        # check template name is exist
        template_name = template_info.name
        if template_name:
            template = session.scalar(
                select(PipelineCustomizedTemplate)
                .where(
                    PipelineCustomizedTemplate.name == template_name,
                    PipelineCustomizedTemplate.tenant_id == current_tenant_id,
                    PipelineCustomizedTemplate.id != template_id,
                )
                .limit(1)
            )
            if template:
                raise ValueError("Template name is already exists")
        icon_info = template_info.icon_info.model_dump()
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=current_tenant_id,
            upload_file_ids=tuple(
                sorted(added_trusted_upload_file_ids(previous=customized_template.icon, current=icon_info))
            ),
        )
        customized_template.name = template_info.name
        customized_template.description = template_info.description
        customized_template.icon = icon_info
        customized_template.updated_by = current_user.id
        session.commit()
        return customized_template

    @classmethod
    def delete_customized_pipeline_template(
        cls, template_id: str, current_tenant_id: str | None = None, *, session: Session
    ):
        """
        Delete customized pipeline template.
        """
        current_tenant_id = resolve_tenant_id_fallback(current_tenant_id)
        customized_template: PipelineCustomizedTemplate | None = session.scalar(
            select(PipelineCustomizedTemplate)
            .where(
                PipelineCustomizedTemplate.id == template_id,
                PipelineCustomizedTemplate.tenant_id == current_tenant_id,
            )
            .limit(1)
        )
        if not customized_template:
            raise ValueError("Customized pipeline template not found.")
        session.delete(customized_template)
        session.commit()

    def get_draft_workflow(self, pipeline: Pipeline) -> Workflow | None:
        return get_pipeline_workflow(pipeline, self._session, published=False)

    def get_published_workflow(self, pipeline: Pipeline) -> Workflow | None:
        return get_pipeline_workflow(pipeline, self._session, published=True)

    def run_datasource_workflow_node(
        self,
        pipeline: Pipeline,
        node_id: str,
        user_inputs: dict[str, Any],
        account: Account,
        datasource_type: str,
        is_published: bool,
        credential_id: str | None = None,
        *,
        resolve_credentials: Callable[[str, str, str, str | None], Mapping[str, Any]],
    ) -> Generator[Mapping[str, Any]]:
        """
        Run published workflow datasource
        """
        workflow = self.get_published_workflow(pipeline) if is_published else self.get_draft_workflow(pipeline)
        return stream_datasource_node(
            workflow=workflow,
            tenant_id=pipeline.tenant_id,
            actor_id=account.id,
            node_id=node_id,
            user_inputs=user_inputs,
            datasource_type=datasource_type,
            credentials=lambda provider, plugin_id, saved_id: resolve_credentials(
                pipeline.tenant_id, provider, plugin_id, credential_id or saved_id
            ),
        )

    @staticmethod
    def publish_customized_pipeline_template(
        pipeline: Pipeline,
        dataset: Dataset,
        args: dict[str, Any],
        current_user: Account,
        *,
        session: Session,
    ) -> None:
        """Publish a customized template from a caller-validated pipeline and dataset."""
        if not pipeline.workflow_id:
            raise RagPipelineResourceNotFoundError("Pipeline workflow not found")
        workflow = session.scalar(
            select(Workflow).where(
                Workflow.id == pipeline.workflow_id,
                Workflow.tenant_id == pipeline.tenant_id,
                Workflow.app_id == pipeline.id,
            )
        )
        if not workflow:
            raise RagPipelineResourceNotFoundError("Workflow not found")
        draft_workflow_id = session.scalar(
            select(Workflow.id).where(
                Workflow.tenant_id == pipeline.tenant_id,
                Workflow.app_id == pipeline.id,
                Workflow.version == Workflow.VERSION_DRAFT,
            )
        )
        if not draft_workflow_id:
            raise RagPipelineResourceNotFoundError("Draft workflow not found")

        # check template name is exist
        template = session.scalar(
            select(PipelineCustomizedTemplate)
            .where(
                PipelineCustomizedTemplate.name == args["name"],
                PipelineCustomizedTemplate.tenant_id == pipeline.tenant_id,
            )
            .limit(1)
        )
        if template:
            raise ValueError("Template name is already exists")

        max_position = session.scalar(
            select(func.max(PipelineCustomizedTemplate.position)).where(
                PipelineCustomizedTemplate.tenant_id == pipeline.tenant_id
            )
        )

        rag_pipeline_dsl_service = RagPipelineDslService(session)
        dsl = rag_pipeline_dsl_service.export_rag_pipeline_dsl(pipeline=pipeline, include_secret=True)
        icon_info = args["icon_info"]
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=pipeline.tenant_id,
            upload_file_ids=tuple(sorted(trusted_upload_file_ids(icon_info))),
        )
        pipeline_customized_template = PipelineCustomizedTemplate(
            name=args["name"],
            description=args["description"],
            icon=icon_info,
            tenant_id=pipeline.tenant_id,
            yaml_content=dsl,
            install_count=0,
            position=max_position + 1 if max_position else 1,
            chunk_structure=dataset.chunk_structure,
            language="en-US",
            created_by=current_user.id,
        )
        session.add(pipeline_customized_template)
        session.commit()

    def is_workflow_exist(self, pipeline: Pipeline) -> bool:
        return (
            self._session.scalar(
                select(func.count(Workflow.id)).where(
                    Workflow.tenant_id == pipeline.tenant_id,
                    Workflow.app_id == pipeline.id,
                    Workflow.version == Workflow.VERSION_DRAFT,
                )
            )
            or 0
        ) > 0

    def retry_error_document(
        self,
        dataset: Dataset,
        document: Document,
        user: Account | EndUser,
        *,
        generator: PipelineGenerator,
    ):
        """
        Retry error document
        """
        document_pipeline_execution_log = latest_document_execution_log(self._session, document)
        if not document_pipeline_execution_log or document_pipeline_execution_log.pipeline_id != dataset.pipeline_id:
            raise ValueError("Document pipeline execution log not found")
        pipeline = self._session.get(Pipeline, document_pipeline_execution_log.pipeline_id)
        if (
            not pipeline
            or pipeline.tenant_id != dataset.tenant_id
            or document.tenant_id != dataset.tenant_id
            or document.dataset_id != dataset.id
        ):
            raise ValueError("Pipeline not found")
        # convert to app config
        workflow = self.get_published_workflow(pipeline)
        if not workflow:
            raise ValueError("Workflow not found")
        generator.generate(
            session=self._session,
            pipeline=pipeline,
            workflow=workflow,
            user=user,
            args={
                "inputs": document_pipeline_execution_log.input_data,
                "start_node_id": document_pipeline_execution_log.datasource_node_id,
                "datasource_type": document_pipeline_execution_log.datasource_type,
                "datasource_info_list": [json.loads(document_pipeline_execution_log.datasource_info)],
                "original_document_id": document.id,
                "execution_log_id": document.pipeline_execution_log_id,
                "retry_started_at": document.processing_started_at,
            },
            invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
            streaming=False,
            call_depth=0,
            workflow_thread_pool_id=None,
            is_retry=True,
            credential_actor_id=user.id
            if isinstance(user, Account) and user.current_tenant_id == dataset.tenant_id
            else None,
        )

    def get_datasource_plugins(
        self,
        tenant_id: str,
        dataset_id: str,
        is_published: bool,
        *,
        credential_query: CredentialQuery,
        datasource_providers: DatasourceProviderService,
    ) -> list[dict]:
        """
        Get datasource plugins
        """
        dataset: Dataset | None = self._session.scalar(
            select(Dataset)
            .where(
                Dataset.id == dataset_id,
                Dataset.tenant_id == tenant_id,
            )
            .limit(1)
        )
        if not dataset:
            raise ValueError("Dataset not found")
        pipeline: Pipeline | None = self._session.scalar(
            select(Pipeline)
            .where(
                Pipeline.id == dataset.pipeline_id,
                Pipeline.tenant_id == tenant_id,
            )
            .limit(1)
        )
        if not pipeline:
            raise ValueError("Pipeline not found")

        workflow: Workflow | None = None
        if is_published:
            workflow = self.get_published_workflow(pipeline=pipeline)
        else:
            workflow = self.get_draft_workflow(pipeline=pipeline)
        if not pipeline or not workflow:
            raise ValueError("Pipeline or workflow not found")

        datasource_nodes = workflow.graph_dict.get("nodes", [])
        datasource_plugins = []
        for datasource_node in datasource_nodes:
            if datasource_node.get("data", {}).get("type") == "datasource":
                datasource_node_data = datasource_node["data"]
                if not datasource_node_data:
                    continue

                variables = workflow.rag_pipeline_variables
                variables_map = {item["variable"]: item for item in variables} if variables else {}

                datasource_parameters = datasource_node_data.get("datasource_parameters", {})
                referenced = datasource_variable_names(datasource_parameters)
                user_input_variables = [value for key, value in variables_map.items() if key in referenced]

                # get credentials
                credentials: list[dict[Any, Any]] = datasource_providers.list_datasource_credentials(
                    tenant_id=tenant_id,
                    provider=datasource_node_data.get("provider_name"),
                    plugin_id=datasource_node_data.get("plugin_id"),
                    credential_query=credential_query,
                )
                credential_info_list: list[Any] = []
                for credential in credentials:
                    credential_info_list.append(
                        {
                            "id": credential.get("id"),
                            "name": credential.get("name"),
                            "type": credential.get("type"),
                            "is_default": credential.get("is_default"),
                        }
                    )

                datasource_plugins.append(
                    {
                        "node_id": datasource_node.get("id"),
                        "plugin_id": datasource_node_data.get("plugin_id"),
                        "provider_name": datasource_node_data.get("provider_name"),
                        "datasource_type": datasource_node_data.get("provider_type"),
                        "title": datasource_node_data.get("title"),
                        "user_input_variables": user_input_variables,
                        "credentials": credential_info_list,
                    }
                )

        return datasource_plugins

    def get_pipeline(self, tenant_id: str, dataset_id: str) -> Pipeline:
        """
        Get pipeline
        """
        dataset: Dataset | None = self._session.scalar(
            select(Dataset)
            .where(
                Dataset.id == dataset_id,
                Dataset.tenant_id == tenant_id,
            )
            .limit(1)
        )
        if not dataset:
            raise ValueError("Dataset not found")
        pipeline: Pipeline | None = self._session.scalar(
            select(Pipeline)
            .where(
                Pipeline.id == dataset.pipeline_id,
                Pipeline.tenant_id == tenant_id,
            )
            .limit(1)
        )
        if not pipeline:
            raise ValueError("Pipeline not found")
        return pipeline


def stream_datasource_node(
    *,
    workflow: Workflow | None,
    tenant_id: str,
    actor_id: str,
    node_id: str,
    user_inputs: dict[str, Any],
    datasource_type: str,
    credentials: Callable[[str, str, str | None], Mapping[str, Any]],
) -> Generator[Mapping[str, Any]]:
    """Stream a selected workflow snapshot without retaining its database session."""
    try:
        if not workflow:
            raise ValueError("Workflow not initialized")

        # run draft workflow node
        datasource_node_data = None
        datasource_nodes = workflow.graph_dict.get("nodes", [])
        for datasource_node in datasource_nodes:
            if datasource_node.get("id") == node_id:
                datasource_node_data = datasource_node.get("data", {})
                break
        if not datasource_node_data:
            raise ValueError("Datasource node data not found")

        if datasource_node_data.get("provider_type", datasource_type) != datasource_type:
            raise ValueError("Datasource type does not match the workflow node")
        variables_map = resolve_datasource_parameters(
            datasource_node_data.get("datasource_parameters", {}), user_inputs
        )

        datasource_runtime = DatasourceManager.get_datasource_runtime(
            provider_id=f"{datasource_node_data.get('plugin_id')}/{datasource_node_data.get('provider_name')}",
            datasource_name=datasource_node_data.get("datasource_name"),
            tenant_id=tenant_id,
            datasource_type=DatasourceProviderType(datasource_type),
        )
        datasource_runtime.runtime.credentials = dict(
            credentials(
                datasource_node_data["provider_name"],
                datasource_node_data["plugin_id"],
                datasource_node_data.get("credential_id"),
            )
        )
        match datasource_type:
            case DatasourceProviderType.ONLINE_DOCUMENT:
                datasource_runtime = cast(OnlineDocumentDatasourcePlugin, datasource_runtime)
                online_document_result: Generator[OnlineDocumentPagesMessage] = (
                    datasource_runtime.get_online_document_pages(
                        user_id=actor_id,
                        datasource_parameters={**user_inputs, **variables_map},
                        provider_type=datasource_runtime.datasource_provider_type(),
                    )
                )
                start_time = time.time()
                start_event = DatasourceProcessingEvent(
                    total=0,
                    completed=0,
                )
                yield start_event.model_dump()
                try:
                    for online_document_message in online_document_result:
                        end_time = time.time()
                        online_document_event = DatasourceCompletedEvent(
                            data=online_document_message.result, time_consuming=round(end_time - start_time, 2)
                        )
                        yield online_document_event.model_dump()
                except Exception as e:
                    logger.exception("Error during online document.")
                    yield DatasourceErrorEvent(error=str(e)).model_dump()
            case DatasourceProviderType.ONLINE_DRIVE:
                datasource_runtime = cast(OnlineDriveDatasourcePlugin, datasource_runtime)
                navigation = {**variables_map, **user_inputs}
                if not navigation.get("next_page_parameters"):
                    navigation.pop("next_page_parameters", None)
                online_drive_result: Generator[OnlineDriveBrowseFilesResponse] = (
                    datasource_runtime.online_drive_browse_files(
                        user_id=actor_id,
                        request=OnlineDriveBrowseFilesRequest.model_validate(navigation),
                        provider_type=datasource_runtime.datasource_provider_type(),
                    )
                )
                start_time = time.time()
                start_event = DatasourceProcessingEvent(
                    total=0,
                    completed=0,
                )
                yield start_event.model_dump()
                for online_drive_message in online_drive_result:
                    end_time = time.time()
                    online_drive_event = DatasourceCompletedEvent(
                        data=online_drive_message.result,
                        time_consuming=round(end_time - start_time, 2),
                        total=None,
                        completed=None,
                    )
                    yield online_drive_event.model_dump()
            case DatasourceProviderType.WEBSITE_CRAWL:
                datasource_runtime = cast(WebsiteCrawlDatasourcePlugin, datasource_runtime)
                website_crawl_result: Generator[WebsiteCrawlMessage] = datasource_runtime.get_website_crawl(
                    user_id=actor_id,
                    datasource_parameters=variables_map,
                    provider_type=datasource_runtime.datasource_provider_type(),
                )
                start_time = time.time()
                try:
                    for website_crawl_message in website_crawl_result:
                        end_time = time.time()
                        crawl_event: DatasourceCompletedEvent | DatasourceProcessingEvent
                        if website_crawl_message.result.status == "completed":
                            crawl_event = DatasourceCompletedEvent(
                                data=website_crawl_message.result.web_info_list or [],
                                total=website_crawl_message.result.total,
                                completed=website_crawl_message.result.completed,
                                time_consuming=round(end_time - start_time, 2),
                            )
                        else:
                            crawl_event = DatasourceProcessingEvent(
                                total=website_crawl_message.result.total,
                                completed=website_crawl_message.result.completed,
                            )
                        yield crawl_event.model_dump()
                except Exception as e:
                    logger.exception("Error during website crawl.")
                    yield DatasourceErrorEvent(error=str(e)).model_dump()
            case _:
                raise ValueError(f"Unsupported datasource provider: {datasource_runtime.datasource_provider_type}")
    except SQLAlchemyError:
        logger.exception("Failed to load datasource configuration")
        yield DatasourceErrorEvent(error="Failed to load datasource configuration").model_dump()
    except Exception as e:
        logger.exception("Error in run_datasource_workflow_node.")
        yield DatasourceErrorEvent(error=str(e)).model_dump()
