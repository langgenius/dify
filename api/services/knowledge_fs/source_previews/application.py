from machinery.context import RequestContext
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.source_previews.contracts import (
    DatasourcePreviews,
    DatasourceSelection,
    KnowledgeFSSourcePreviewKind,
    PreviewJob,
    PreviewJobsGateway,
    PreviewJobView,
    SourcePreview,
    WebsitePreviewRequest,
)
from services.knowledge_fs.source_previews.errors import PreviewUrlMissingError
from services.knowledge_fs.space_access.contracts import WorkspaceAccess


class SourcePreviewsService:
    def __init__(
        self, *, previews: DatasourcePreviews, workspace_access: WorkspaceAccess, jobs: PreviewJobsGateway
    ) -> None:
        self._previews = previews
        self._workspace_access = workspace_access
        self._jobs = jobs

    def preview(self, *, context: RequestContext, selection: DatasourceSelection) -> SourcePreview:
        return self._previews.preview(
            workspace_id=context.active_workspace_id, account_id=context.account_id, selection=selection
        )

    def start_website_preview(
        self, *, context: RequestContext, selection: DatasourceSelection, request: WebsitePreviewRequest
    ) -> str:
        """Queue a crawl of the website the member may read with the chosen credential; returns the job id."""
        self._previews.require_visible_credential(
            workspace_id=context.active_workspace_id, account_id=context.account_id, selection=selection
        )
        root_url = request.parameters.get("url")
        if not isinstance(root_url, str) or not root_url.strip():
            raise PreviewUrlMissingError("Website preview URL is required")
        grant = self._workspace_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            operation=KnowledgeFSOperation.CREATE_NAMESPACE_SOURCE_PREVIEW,
        )
        return self._jobs.create(grant=grant, request=request, root_url=root_url)

    def get_website_preview(self, *, context: RequestContext, job_id: str) -> PreviewJobView:
        grant = self._workspace_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            operation=KnowledgeFSOperation.GET_NAMESPACE_SOURCE_PREVIEW,
        )
        job = self._jobs.get(grant=grant, job_id=job_id)
        return PreviewJobView(
            job_id=job.job_id, status=job.state.console_status, result=_crawled(job) if job.state.has_pages else None
        )

    def cancel_website_preview(self, *, context: RequestContext, job_id: str) -> PreviewJobView:
        grant = self._workspace_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            operation=KnowledgeFSOperation.CANCEL_NAMESPACE_SOURCE_PREVIEW,
        )
        job = self._jobs.cancel(grant=grant, job_id=job_id)
        return PreviewJobView(job_id=job.job_id, status=job.state.console_status)


def _crawled(job: PreviewJob) -> SourcePreview:
    return SourcePreview(
        kind=KnowledgeFSSourcePreviewKind.WEBSITE_CRAWL,
        configuration_fingerprint=job.configuration_fingerprint,
        pages=job.pages,
    )
