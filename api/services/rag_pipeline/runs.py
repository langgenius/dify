"""Console pipeline executions and run-history use cases."""

from typing import Any, Protocol

from fields.workflow_run_fields import (
    WorkflowRunDetailResponse,
    WorkflowRunNodeExecutionListResponse,
    WorkflowRunNodeExecutionResponse,
    WorkflowRunPaginationResponse,
)
from services.errors.app import WorkflowNotFoundError
from services.knowledge.entities.resource_scope import DocumentRef
from services.rag_pipeline.entity.workflow import PipelineScope


class PipelineExecution(Protocol):
    def generate(
        self,
        scope: PipelineScope,
        args: dict[str, Any],
        *,
        published: bool,
        preview: bool,
        streaming: bool,
        credential_actor_id: str | None,
    ) -> Any: ...

    def datasource(
        self,
        scope: PipelineScope,
        node_id: str,
        inputs: dict[str, Any],
        datasource_type: str,
        credential_id: str | None,
        *,
        published: bool,
        credential_actor_id: str | None,
    ) -> Any: ...


class WorkflowRunEngine(PipelineExecution, Protocol):
    def retry_document(self, ref: DocumentRef, account_id: str) -> None: ...
    def container(self, scope: PipelineScope, node_id: str, args: dict[str, Any], *, loop: bool) -> Any: ...
    def preview(
        self,
        scope: PipelineScope,
        node_id: str,
        inputs: dict[str, Any],
        datasource_type: str,
        credential_id: str | None,
    ) -> dict[str, Any]: ...
    def run_node(
        self, scope: PipelineScope, node_id: str, inputs: dict[str, Any]
    ) -> WorkflowRunNodeExecutionResponse | None: ...
    def inspect_variables(self, scope: PipelineScope, args: dict[str, Any]) -> WorkflowRunNodeExecutionResponse: ...
    def stop(self, scope: PipelineScope, task_id: str) -> bool: ...


class RunHistory(Protocol):
    def list_runs(self, scope: PipelineScope, last_id: str | None, limit: int) -> WorkflowRunPaginationResponse: ...
    def detail(self, scope: PipelineScope, run_id: str) -> WorkflowRunDetailResponse | None: ...
    def executions(self, scope: PipelineScope, run_id: str) -> WorkflowRunNodeExecutionListResponse | None: ...
    def last_execution(self, scope: PipelineScope, node_id: str) -> WorkflowRunNodeExecutionResponse | None: ...


class PipelineRuns:
    def __init__(self, engine: WorkflowRunEngine, history: RunHistory) -> None:
        self._engine = engine
        self._history = history
        self.preview = engine.preview
        self.inspect_variables = engine.inspect_variables
        self.list_runs = history.list_runs

    def retry_document(self, ref: DocumentRef, account_id: str) -> None:
        self._engine.retry_document(ref, account_id)

    def run_draft(self, scope: PipelineScope, args: dict[str, Any]):
        return self._engine.generate(
            scope, args, published=False, preview=True, streaming=True, credential_actor_id=scope.context.account_id
        )

    def run_published(self, scope: PipelineScope, args: dict[str, Any]):
        return self._engine.generate(
            scope,
            args,
            published=True,
            preview=args["is_preview"],
            streaming=args["response_mode"] == "streaming",
            credential_actor_id=scope.context.account_id,
        )

    def datasource(
        self,
        scope: PipelineScope,
        node_id: str,
        inputs: dict[str, Any],
        datasource_type: str,
        credential_id: str | None,
        *,
        published: bool,
    ):
        """Run the selected console node with the admitted member's credential grants."""
        return self._engine.datasource(
            scope,
            node_id,
            inputs,
            datasource_type,
            credential_id,
            published=published,
            credential_actor_id=scope.context.account_id,
        )

    def run_iteration(self, scope: PipelineScope, node_id: str, args: dict[str, Any]):
        return self._engine.container(scope, node_id, args, loop=False)

    def run_loop(self, scope: PipelineScope, node_id: str, args: dict[str, Any]):
        return self._engine.container(scope, node_id, args, loop=True)

    def run_node(self, scope: PipelineScope, node_id: str, inputs: dict[str, Any]) -> WorkflowRunNodeExecutionResponse:
        row = self._engine.run_node(scope, node_id, inputs)
        if row is None:
            raise WorkflowNotFoundError("Workflow node execution not found")
        return row

    def stop(self, scope: PipelineScope, task_id: str) -> None:
        if not self._engine.stop(scope, task_id):
            raise WorkflowNotFoundError("Workflow task not found")

    def detail(self, scope: PipelineScope, run_id: str) -> WorkflowRunDetailResponse:
        run = self._history.detail(scope, run_id)
        if run is None:
            raise WorkflowNotFoundError("Workflow run not found")
        return run

    def executions(self, scope: PipelineScope, run_id: str) -> WorkflowRunNodeExecutionListResponse:
        return self._history.executions(scope, run_id) or WorkflowRunNodeExecutionListResponse(data=[])

    def last_execution(self, scope: PipelineScope, node_id: str) -> WorkflowRunNodeExecutionResponse:
        row = self._history.last_execution(scope, node_id)
        if row is None:
            raise WorkflowNotFoundError("last run not found")
        return row
