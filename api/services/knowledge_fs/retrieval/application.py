"""Use cases of retrieval on an Agent Knowledge Base: streamed queries and research tasks."""

from dataclasses import replace

from machinery.context import RequestContext
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.query_image_previews.contracts import (
    QueryImagePreviews,
    attach_previews,
    load_previews,
)
from services.knowledge_fs.retrieval.contracts import (
    AdmittedQuery,
    EventStream,
    QueryImageReferences,
    ResearchTask,
    ResearchTaskEventsRequest,
    ResearchTaskPage,
    ResearchTaskPartialPage,
    ResearchTaskPlan,
    ResearchTaskPlanRequest,
    ResearchTaskRequest,
    RetrievalGateway,
    RetrievalStreams,
    StreamAdmission,
    StreamCredentials,
)
from services.knowledge_fs.space_access.contracts import SpaceAccess, SpaceGrant


class RetrievalService:
    def __init__(
        self,
        *,
        space_access: SpaceAccess,
        gateway: RetrievalGateway,
        streams: RetrievalStreams,
        query_images: QueryImageReferences,
        query_image_previews: QueryImagePreviews,
    ) -> None:
        self._space_access = space_access
        self._gateway = gateway
        self._streams = streams
        self._query_images = query_images
        self._query_image_previews = query_image_previews

    def admit_query(
        self, *, context: RequestContext, control_space_id: str, query_image_ids: tuple[str, ...]
    ) -> StreamAdmission:
        """Admit one streamed query: the caller is authorized first, then its images are checked and marked used.

        A refused caller leaves the images as they were.
        """
        admission = self.admit_query_stream(context=context, control_space_id=control_space_id)
        self._query_images.check(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            upload_file_ids=query_image_ids,
            mark_used=True,
        )
        return admission

    def admit_query_stream(self, *, context: RequestContext, control_space_id: str) -> StreamAdmission:
        """Issue the capability for one streamed query without looking at the query itself."""
        return _admission(
            self._space_access.authorize(
                workspace_id=context.active_workspace_id,
                account_id=context.account_id,
                control_space_id=control_space_id,
                operation=KnowledgeFSOperation.CREATE_QUERY,
            )
        )

    def admit_research_task_events(
        self, *, context: RequestContext, control_space_id: str, task_id: str
    ) -> StreamAdmission:
        return _admission(
            self._space_access.authorize(
                workspace_id=context.active_workspace_id,
                account_id=context.account_id,
                control_space_id=control_space_id,
                operation=KnowledgeFSOperation.STREAM_RESEARCH_TASK,
                resource_id=task_id,
            )
        )

    def stream_query(self, *, credentials: StreamCredentials, query: AdmittedQuery) -> EventStream:
        return self._streams.open_query(credentials=credentials, query=query)

    def stream_research_task_events(
        self, *, credentials: StreamCredentials, request: ResearchTaskEventsRequest
    ) -> EventStream:
        return self._streams.open_research_task_events(credentials=credentials, request=request)

    def list_research_tasks(
        self, *, context: RequestContext, control_space_id: str, cursor: str | None
    ) -> ResearchTaskPage:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.LIST_RESEARCH_TASKS, resource_id=None)
        page = self._gateway.list_research_tasks(grant=grant, cursor=cursor)
        return replace(page, data=self._with_previews(page.data, context=context))

    def create_research_task(
        self, *, context: RequestContext, control_space_id: str, request: ResearchTaskRequest
    ) -> ResearchTask:
        """Create a research task; the caller is authorized before its images are marked used."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.CREATE_RESEARCH_TASK, resource_id=None)
        self._query_images.check(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            upload_file_ids=request.query_image_ids,
            mark_used=True,
        )
        task = self._gateway.create_research_task(grant=grant, request=request)
        return self._with_previews((task,), context=context)[0]

    def plan_research_task(
        self, *, context: RequestContext, control_space_id: str, request: ResearchTaskPlanRequest
    ) -> ResearchTaskPlan:
        self._query_images.check(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            upload_file_ids=request.query_image_ids,
            mark_used=False,
        )
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.PLAN_RESEARCH_TASK, resource_id=None)
        return self._gateway.plan_research_task(grant=grant, request=request)

    def get_research_task(self, *, context: RequestContext, control_space_id: str, task_id: str) -> ResearchTask:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.GET_RESEARCH_TASK, resource_id=task_id)
        task = self._gateway.get_research_task(grant=grant, task_id=task_id)
        return self._with_previews((task,), context=context)[0]

    def cancel_research_task(self, *, context: RequestContext, control_space_id: str, task_id: str) -> ResearchTask:
        """Cancel the task; the reply's query images are returned as KnowledgeFS sent them, without previews."""
        grant = self._grant(
            context,
            control_space_id,
            KnowledgeFSOperation.CANCEL_RESEARCH_TASK,
            resource_id=task_id,
        )
        return self._gateway.cancel_research_task(grant=grant, task_id=task_id)

    def list_research_task_partials(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        task_id: str,
        cursor: str | None,
        limit: int,
    ) -> ResearchTaskPartialPage:
        grant = self._grant(
            context,
            control_space_id,
            KnowledgeFSOperation.LIST_RESEARCH_TASK_PARTIALS,
            resource_id=task_id,
        )
        return self._gateway.list_research_task_partials(grant=grant, task_id=task_id, cursor=cursor, limit=limit)

    def _grant(
        self,
        context: RequestContext,
        control_space_id: str,
        operation: KnowledgeFSOperation,
        *,
        resource_id: str | None,
    ) -> SpaceGrant:
        return self._space_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            operation=operation,
            resource_id=resource_id,
        )

    def _with_previews(self, tasks: tuple[ResearchTask, ...], *, context: RequestContext) -> tuple[ResearchTask, ...]:
        # One preview lookup for the images of all tasks, as one page of tasks is shown at once.
        loaded = load_previews(
            (image for task in tasks for image in task.query_images),
            previews=self._query_image_previews,
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
        )
        return tuple(replace(task, query_images=attach_previews(task.query_images, loaded)) for task in tasks)


def _admission(grant: SpaceGrant) -> StreamAdmission:
    return StreamAdmission(
        knowledge_space_id=grant.knowledge_space_id,
        capability_token=grant.capability_token,
        trace_id=grant.trace_id,
        expires_at=grant.expires_at,
    )
