import json
import logging
import time
from collections.abc import Callable, Generator, Mapping
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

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
from models import Account
from models.dataset import (  # type: ignore
    Dataset,
    Document,
    Pipeline,
)
from models.model import EndUser
from models.workflow import (
    Workflow,
)
from repositories.knowledge.document_repository import latest_document_execution_log
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow
from services.rag_pipeline.datasource_parameters import resolve_datasource_parameters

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

    def get_draft_workflow(self, pipeline: Pipeline) -> Workflow | None:
        return get_pipeline_workflow(pipeline, self._session, published=False)

    def get_published_workflow(self, pipeline: Pipeline) -> Workflow | None:
        return get_pipeline_workflow(pipeline, self._session, published=True)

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
        document_pipeline_execution_log = latest_document_execution_log(self._session, document.id)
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
            dataset=dataset,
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

        resolved_credentials = dict(
            credentials(
                datasource_node_data["provider_name"],
                datasource_node_data["plugin_id"],
                datasource_node_data.get("credential_id"),
            )
        )
        datasource_runtime = DatasourceManager.get_datasource_runtime(
            provider_id=f"{datasource_node_data.get('plugin_id')}/{datasource_node_data.get('provider_name')}",
            datasource_name=datasource_node_data.get("datasource_name"),
            tenant_id=tenant_id,
            datasource_type=DatasourceProviderType(datasource_type),
        )
        datasource_runtime.runtime.credentials = resolved_credentials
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
        logger.exception("Datasource node execution failed")
        yield DatasourceErrorEvent(error=str(e)).model_dump()
