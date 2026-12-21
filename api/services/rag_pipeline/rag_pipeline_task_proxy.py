import json
import logging
from collections.abc import Sequence
from functools import cached_property
from typing import TypedDict

from celery import Celery, signature
from celery.canvas import Signature

from configs import dify_config
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from enums import (
    CloudPlan,
    DeploymentEdition,
)
from enums.creator import CreatorUserRole
from services.entities.upload_file import FileUploadActor
from services.feature_service import FeatureService
from services.file_service import FileService
from services.rag_pipeline.adapters.queue import TenantIsolatedTaskQueue

logger = logging.getLogger(__name__)


class RagPipelineTaskPayload(TypedDict):
    """Keyword arguments every rag pipeline task accepts.

    Preconditions:
        The proxy uploaded the invoke entities to the file named by
        rag_pipeline_invoke_entities_file_id on behalf of the workspace named by tenant_id.
    Postconditions:
        A task dispatched with this payload reads the entities back from that file and
        reconstructs its trusted workspace scope from the tenant id.
    """

    rag_pipeline_invoke_entities_file_id: str
    tenant_id: str


def dispatch_pipeline_jobs(jobs: Sequence[RagPipelineInvokeEntity], *, files: FileService) -> None:
    first = jobs[0]
    RagPipelineTaskProxy(first.tenant_id, first.user_id, jobs, files=files).delay()


class RagPipelineTaskProxy:
    """Upload the invoke entities of a dispatch and start the pipeline task that consumes them.

    The celery application publishing the pipeline task and the tenant-isolated task queue
    holding deferred files are constructor dependencies: the dispatch hands its signatures to
    that application and its pending files to that queue. Production leaves both dependencies
    unset and therefore publishes through celery's current application and the redis-backed
    queue of the dataset tenant, while a caller owning other infrastructure can hand in the
    implementations bound to it.
    """

    # Default uploaded file name for rag pipeline invoke entities
    _RAG_PIPELINE_INVOKE_ENTITIES_FILE_NAME = "rag_pipeline_invoke_entities.json"

    def __init__(
        self,
        dataset_tenant_id: str,
        user_id: str,
        rag_pipeline_invoke_entities: Sequence[RagPipelineInvokeEntity],
        *,
        celery_app: Celery | None = None,
        task_queue: TenantIsolatedTaskQueue | None = None,
        files: FileService,
    ) -> None:
        self._dataset_tenant_id = dataset_tenant_id
        self._user_id = user_id
        self._rag_pipeline_invoke_entities = rag_pipeline_invoke_entities
        self._celery_app = celery_app
        self._files = files
        self._tenant_isolated_task_queue = (
            TenantIsolatedTaskQueue(dataset_tenant_id, "pipeline") if task_queue is None else task_queue
        )

    def _task_signature(self, task: str, queue: str) -> Signature:
        """Build the signature publishing ``task`` to ``queue``.
        Preconditions:
            `task` names one of the rag pipeline tasks and `queue` is the pipeline
            queue that task is configured to consume.
        Postconditions:
            Returns a signature bound to the injected celery application, or to celery's
            current application when the dependency was not injected.
        """
        if self._celery_app is None:
            return signature(task, queue=queue)
        return self._celery_app.signature(task, queue=queue)

    @cached_property
    def features(self):
        return FeatureService.get_features(self._dataset_tenant_id, exclude_vector_space=True)

    def _upload_invoke_entities(self) -> str:
        text = [item.model_dump() for item in self._rag_pipeline_invoke_entities]
        # Convert list to proper JSON string
        json_text = json.dumps(text)
        upload_file = self._files.upload_text(
            actor=FileUploadActor(id=self._user_id, creator_role=CreatorUserRole.ACCOUNT),
            tenant_id=self._dataset_tenant_id,
            text=json_text,
            text_name=self._RAG_PIPELINE_INVOKE_ENTITIES_FILE_NAME,
        )
        logger.info(
            "tenant %s upload %d invoke entities", self._dataset_tenant_id, len(self._rag_pipeline_invoke_entities)
        )
        return upload_file.id

    def _pipeline_task_kwargs(self, upload_file_id: str) -> RagPipelineTaskPayload:
        """Build the keyword arguments dispatching the pipeline task for an uploaded file.

        Postconditions:
            The returned payload carries the uploaded file id and this proxy's tenant id, so
            the consuming task reads exactly the entities this dispatch uploaded.
        """
        return RagPipelineTaskPayload(
            rag_pipeline_invoke_entities_file_id=upload_file_id,
            tenant_id=self._dataset_tenant_id,
        )

    def _send_to_direct_queue(self, upload_file_id: str, task_func: Signature):
        logger.info("tenant %s send file %s to direct queue", self._dataset_tenant_id, upload_file_id)
        task_func.delay(**self._pipeline_task_kwargs(upload_file_id))

    def _send_to_tenant_queue(self, upload_file_id: str, task_func: Signature):
        logger.info("tenant %s send file %s to tenant queue", self._dataset_tenant_id, upload_file_id)
        if self._tenant_isolated_task_queue.get_task_key():
            # Add to waiting queue using List operations (lpush)
            self._tenant_isolated_task_queue.push_tasks([upload_file_id])
            logger.info("tenant %s push tasks: %s", self._dataset_tenant_id, upload_file_id)
        else:
            # Set flag and execute task
            self._tenant_isolated_task_queue.set_task_waiting_time()
            task_func.delay(**self._pipeline_task_kwargs(upload_file_id))
            logger.info("tenant %s init tasks: %s", self._dataset_tenant_id, upload_file_id)

    def _send_to_default_tenant_queue(self, upload_file_id: str) -> Signature:
        """Send the file to the default tenant-isolated pipeline queue.

        Postconditions:
            Returns the celery signature dispatched for the file.
        """
        task_func = self._task_signature("tasks.rag_pipeline.rag_pipeline_run_task.rag_pipeline_run_task", "pipeline")
        self._send_to_tenant_queue(upload_file_id, task_func)
        return task_func

    def _send_to_priority_tenant_queue(self, upload_file_id: str) -> Signature:
        """Send the file to the priority tenant-isolated pipeline queue.

        Postconditions:
            Returns the celery signature dispatched for the file.
        """
        task_func = self._task_signature(
            "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task", "priority_pipeline"
        )
        self._send_to_tenant_queue(upload_file_id, task_func)
        return task_func

    def _send_to_priority_direct_queue(self, upload_file_id: str) -> Signature:
        """Send the file to the priority pipeline queue without tenant isolation.

        Postconditions:
            Returns the celery signature dispatched for the file.
        """
        task_func = self._task_signature(
            "tasks.rag_pipeline.priority_rag_pipeline_run_task.priority_rag_pipeline_run_task", "priority_pipeline"
        )
        self._send_to_direct_queue(upload_file_id, task_func)
        return task_func

    def _dispatch(self):
        upload_file_id = self._upload_invoke_entities()
        if not upload_file_id:
            raise ValueError("upload_file_id is empty")

        logger.info("Dispatching tenant %s in %s", self._dataset_tenant_id, dify_config.DEPLOYMENT_EDITION)

        # Cloud queues isolate tenants and prioritize paid plans.
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD:
            if FeatureService.get_workspace_plan(self._dataset_tenant_id) == CloudPlan.SANDBOX:
                # dispatch to normal pipeline queue with tenant isolation for sandbox plan
                self._send_to_default_tenant_queue(upload_file_id)
            else:
                # dispatch to priority pipeline queue with tenant isolation for other plans
                self._send_to_priority_tenant_queue(upload_file_id)
        else:
            # dispatch to priority pipeline queue without tenant isolation for others, e.g.: self-hosted or enterprise
            self._send_to_priority_direct_queue(upload_file_id)

    def delay(self):
        if not self._rag_pipeline_invoke_entities:
            logger.warning(
                "Received empty rag pipeline invoke entities, no tasks delivered: %s %s",
                self._dataset_tenant_id,
                self._user_id,
            )
            return
        self._dispatch()
