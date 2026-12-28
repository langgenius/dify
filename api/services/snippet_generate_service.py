"""
Service for generating snippet workflow executions.

Uses an adapter pattern to bridge CustomizedSnippet with the App-based
WorkflowAppGenerator. The adapter (_SnippetAsApp) provides the minimal App-like
interface needed by the generator, avoiding modifications to core workflow
infrastructure.

Key invariants:
- Snippets always run as WORKFLOW mode (not CHAT or ADVANCED_CHAT).
- The adapter maps snippet.id to app_id in workflow execution records.
- Snippet debugging has no rate limiting (max_active_requests = 0).

Supported execution modes:
- Full workflow run (generate): Runs the entire draft workflow as SSE stream.
- Single node run (run_draft_node): Synchronous single-step debugging for regular nodes.
- Single iteration run (generate_single_iteration): SSE stream for iteration container nodes.
- Single loop run (generate_single_loop): SSE stream for loop container nodes.
"""

import json
import logging
from collections.abc import Callable, Generator, Mapping, Sequence
from typing import Any, NotRequired, TypedDict, cast

from pydantic import TypeAdapter, with_config
from sqlalchemy.orm import Session, make_transient, sessionmaker

from core.app.app_config.features.file_upload.manager import FileUploadConfigManager
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.file_access import DatabaseFileAccessController
from core.workflow.snippet_start import SNIPPET_VIRTUAL_START_NODE_ID
from factories import file_factory
from graphon.file import FileUploadConfig
from graphon.file.models import File
from graphon.graph.scoping import resolve_container_id
from models import Account
from models.model import App, AppMode, EndUser
from models.snippet import CustomizedSnippet
from models.workflow import Workflow, WorkflowNodeExecutionModel
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.snippet_service import SnippetService
from services.workflow_execution_identity import build_workflow_execution_identity
from services.workflow_run_agg import WorkflowRunAgg
from services.workflow_service import WorkflowService

logger = logging.getLogger(__name__)
_file_access_controller = DatabaseFileAccessController()


_FileUploadConfigConverter = Callable[[Mapping[str, Any], bool], FileUploadConfig | None]


@with_config(extra="allow")
class SnippetGraphNode(TypedDict):
    """Persisted node fields used for graph wiring; preserve extra editor metadata."""

    id: str
    data: dict[str, object]
    parentId: NotRequired[str | None]


@with_config(extra="allow")
class SnippetGraphEdge(TypedDict):
    """Persisted edge fields used for graph wiring; preserve extra editor metadata."""

    source: str
    target: str
    sourceHandle: NotRequired[str | None]
    targetHandle: NotRequired[str | None]


@with_config(extra="allow")
class SnippetGraph(TypedDict):
    """Persisted snippet graph with optional legacy node and edge arrays."""

    nodes: NotRequired[list[SnippetGraphNode]]
    edges: NotRequired[list[SnippetGraphEdge]]


_SNIPPET_GRAPH_ADAPTER = TypeAdapter(SnippetGraph)


class _SnippetAsApp:
    """
    Minimal adapter that wraps a CustomizedSnippet to satisfy the App-like
    interface required by WorkflowAppGenerator, WorkflowAppConfigManager,
    and WorkflowService.run_draft_workflow_node.

    Used properties:
    - id: maps to snippet.id (stored as app_id in workflows table)
    - tenant_id: maps to snippet.tenant_id
    - mode: hardcoded to AppMode.WORKFLOW since snippets always run as workflows
    - max_active_requests: defaults to 0 (no limit) for snippet debugging
    - app_model_config_id: None (snippets don't have app model configs)
    - tracing: None (snippets have no app-level tracing configuration)
    """

    id: str
    tenant_id: str
    mode: str
    max_active_requests: int
    app_model_config_id: str | None
    tracing: str | None

    def __init__(self, snippet: CustomizedSnippet) -> None:
        self.id = snippet.id
        self.tenant_id = snippet.tenant_id
        self.mode = AppMode.WORKFLOW.value
        self.max_active_requests = 0
        self.app_model_config_id = None
        self.tracing = None


class SnippetGenerateService:
    """
    Service for running snippet workflow executions.

    Adapts CustomizedSnippet to work with the existing App-based
    WorkflowAppGenerator infrastructure, avoiding duplication of the
    complex workflow execution pipeline.
    """

    # Specific ID for the injected virtual Start node so it can be recognised
    _VIRTUAL_START_NODE_ID = SNIPPET_VIRTUAL_START_NODE_ID

    def __init__(
        self,
        *,
        snippets: SnippetService,
        workflows: WorkflowService,
        session_factory: sessionmaker[Session],
        knowledge_retrieval: KnowledgeRetriever,
    ) -> None:
        self._snippets = snippets
        self._workflows = workflows
        self._sessions = session_factory
        self._knowledge_retrieval = knowledge_retrieval

    @classmethod
    def _is_virtual_start_event(cls, message: Mapping[str, Any] | str) -> bool:
        """
        Return True when *message* is a snippet-only virtual Start node event.

        The virtual Start node is injected purely for snippet execution and is
        not part of the persisted draft graph. Filter its node lifecycle events
        out of the SSE stream so the frontend only receives nodes that exist on
        the canvas.
        """
        if not isinstance(message, Mapping):
            return False

        if message.get("event") not in {"node_started", "node_finished"}:
            return False

        data = message.get("data")
        if not isinstance(data, Mapping):
            return False

        return data.get("node_id") == cls._VIRTUAL_START_NODE_ID

    @classmethod
    def _filter_virtual_start_events(
        cls,
        response: Mapping[str, Any] | Generator[Mapping[str, Any] | str],
    ) -> Mapping[str, Any] | Generator[Mapping[str, Any] | str]:
        """
        Drop snippet virtual Start node lifecycle events from stream responses.

        Blocking responses are returned unchanged because they never expose the
        injected node as a standalone event payload.
        """
        if isinstance(response, Mapping):
            return response

        def _stream() -> Generator[Mapping[str, Any] | str]:
            for message in response:
                if cls._is_virtual_start_event(message):
                    continue
                yield message

        return _stream()

    def generate(
        self,
        snippet: CustomizedSnippet,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        streaming: bool = True,
    ) -> Mapping[str, Any] | Generator[str]:
        """
        Run a snippet's draft workflow.

        Retrieves the draft workflow, adapts the snippet to an App-like proxy,
        then delegates execution to WorkflowAppGenerator.

        If the workflow graph has no Start node, a virtual Start node is injected
        in-memory so that:
        1. Graph validation passes (root node must have execution_type=ROOT).
        2. User inputs are processed into the variable pool by the StartNode logic.

        :param snippet: CustomizedSnippet instance
        :param user: Account or EndUser initiating the run
        :param args: Workflow inputs (must include "inputs" key)
        :param invoke_from: Source of invocation (typically DEBUGGER)
        :param streaming: Whether to stream the response
        :return: Blocking response mapping or SSE streaming generator
        :raises ValueError: If the snippet has no draft workflow
        """
        workflow = self._snippets.get_draft_workflow(snippet=snippet)
        if not workflow:
            raise ValueError("Workflow not initialized")

        # Inject a virtual Start node when the graph doesn't have one.
        workflow = self._ensure_start_node(workflow, snippet)

        # Adapt snippet to App-like interface for WorkflowAppGenerator
        app_proxy = cast(App, _SnippetAsApp(snippet))

        response = WorkflowAppGenerator(
            execution_driver=WorkflowRunAgg.run,
            knowledge_retrieval=self._knowledge_retrieval,
            repository_session_factory=self._sessions,
        ).generate(
            app_model=app_proxy,
            workflow=workflow,
            user=user,
            execution_identity=build_workflow_execution_identity(user),
            args=args,
            invoke_from=invoke_from,
            streaming=streaming,
            call_depth=0,
            allow_human_input=False,
        )

        return WorkflowAppGenerator.convert_to_event_stream(self._filter_virtual_start_events(response))

    def run_published(
        self,
        snippet: CustomizedSnippet,
        user: Account | EndUser,
        args: Mapping[str, Any],
        invoke_from: InvokeFrom,
        workflow_id: str | None = None,
        task_id: str | None = None,
        capture_agent_evaluation_trace: bool = False,
    ) -> Mapping[str, Any]:
        """
        Run a snippet's published workflow in non-streaming (blocking) mode.

        Similar to :meth:`generate` but targets the published workflow instead
        of the draft, and returns the raw blocking response without SSE
        wrapping. Designed for programmatic callers that need direct workflow outputs.

        :param snippet: CustomizedSnippet instance (must be published)
        :param user: Account or EndUser initiating the run
        :param args: Workflow inputs (must include "inputs" key)
        :param invoke_from: Source of invocation
        :return: Blocking response mapping with workflow outputs
        :raises ValueError: If the snippet has no published workflow
        """
        snippet_service = self._snippets
        workflow = (
            snippet_service.get_published_workflow_by_id(snippet, workflow_id)
            if workflow_id
            else snippet_service.get_published_workflow(snippet)
        )
        if not workflow:
            raise ValueError("No published workflow found for snippet")

        # Inject a virtual Start node when the graph doesn't have one.
        workflow = self._ensure_start_node(workflow, snippet)

        app_proxy = cast(App, _SnippetAsApp(snippet))

        response = WorkflowAppGenerator(
            execution_driver=WorkflowRunAgg.run,
            knowledge_retrieval=self._knowledge_retrieval,
            repository_session_factory=self._sessions,
        ).generate(
            app_model=app_proxy,
            workflow=workflow,
            user=user,
            execution_identity=build_workflow_execution_identity(user),
            args=args,
            invoke_from=invoke_from,
            streaming=False,
            call_depth=0,
            task_id=task_id,
            capture_agent_evaluation_trace=capture_agent_evaluation_trace,
            allow_human_input=False,
        )
        return response

    @classmethod
    def ensure_start_node_for_worker(cls, workflow: Workflow, snippet: CustomizedSnippet) -> Workflow:
        """Public wrapper for worker-thread start-node injection."""
        return cls._ensure_start_node(workflow, snippet)

    @classmethod
    def _ensure_start_node(cls, workflow: Workflow, snippet: CustomizedSnippet) -> Workflow:
        """
        Return *workflow* with a Start node.

        If the graph already contains a Start node, the original workflow is
        returned unchanged.  Otherwise a virtual Start node is injected and the
        workflow object is detached from the SQLAlchemy session so the in-memory
        change is never flushed to the database.

        Precondition: workflow.graph_dict is a decoded workflow JSON mapping.
        Postcondition: Existing Start graphs return unchanged; otherwise the virtual
            Start graph is attached only to the transient workflow object.
        Failure: Malformed graph structure raises a Pydantic validation error before
            detachment; container ownership validation errors propagate.
        """
        graph_dict = _SNIPPET_GRAPH_ADAPTER.validate_python(workflow.graph_dict)
        nodes = graph_dict.get("nodes", [])

        has_start = any(node.get("data", {}).get("type") == "start" for node in nodes)
        if has_start:
            return workflow

        modified_graph = cls._inject_virtual_start_node(
            graph_dict=graph_dict,
            input_fields=snippet.input_fields_list,
        )

        # Detach from session to prevent accidental DB persistence of the
        # modified graph.  All attributes remain accessible for read.
        make_transient(workflow)
        workflow.graph = json.dumps(modified_graph)
        return workflow

    @classmethod
    def _inject_virtual_start_node(
        cls,
        graph_dict: SnippetGraph,
        input_fields: list[dict[str, object]],
    ) -> SnippetGraph:
        """
        Build a new graph dict with a virtual Start node prepended.

        The virtual Start node is wired to top-level nodes with no incoming
        edges. Container children retain their own entry points.

        Precondition: graph_dict has the validated SnippetGraph shape.
        Postcondition: Returns a copy with the virtual Start wiring and preserves the
            input graph and all extra editor metadata.
        Failure: Ambiguous or invalid container ownership errors propagate.
        :param graph_dict: Original graph configuration.
        :param input_fields: Snippet input field definitions from
            ``CustomizedSnippet.input_fields_list``.
        :return: New graph dict containing the virtual Start node and edges.
        """
        nodes = list(graph_dict.get("nodes", []))
        edges = list(graph_dict.get("edges", []))

        nodes_by_id = {node["id"]: node for node in nodes}
        # A container's entry node has no incoming edges, but is not a graph root.
        nodes_with_incoming: set[str] = set()
        for edge in edges:
            target = edge.get("target")
            if isinstance(target, str):
                nodes_with_incoming.add(target)
        root_candidate_ids = [
            node["id"]
            for node in nodes
            if node["id"] not in nodes_with_incoming and not resolve_container_id(node, nodes_by_id=nodes_by_id)
        ]

        # Build Start node ``variables`` from snippet input fields.
        start_variables: list[dict[str, object]] = []
        for field in input_fields:
            var: dict[str, object] = {
                "variable": field.get("variable", ""),
                "label": field.get("label", field.get("variable", "")),
                "type": field.get("type", "text-input"),
                "required": field.get("required", False),
                "options": field.get("options", []),
            }
            if field.get("max_length") is not None:
                var["max_length"] = field["max_length"]
            start_variables.append(var)

        virtual_start_node: SnippetGraphNode = {
            "id": cls._VIRTUAL_START_NODE_ID,
            "data": {
                "type": "start",
                "title": "Start",
                "variables": start_variables,
            },
        }

        # Create edges from virtual Start to each root candidate.
        new_edges: list[SnippetGraphEdge] = [
            {
                "source": cls._VIRTUAL_START_NODE_ID,
                "sourceHandle": "source",
                "target": root_id,
                "targetHandle": "target",
            }
            for root_id in root_candidate_ids
        ]

        return {
            **graph_dict,
            "nodes": [virtual_start_node, *nodes],
            "edges": [*edges, *new_edges],
        }

    def run_draft_node(
        self,
        snippet: CustomizedSnippet,
        node_id: str,
        user_inputs: Mapping[str, Any],
        account: Account,
        query: str = "",
        files: Sequence[File] | None = None,
    ) -> WorkflowNodeExecutionModel:
        """
        Run a single node in a snippet's draft workflow (single-step debugging).

        Retrieves the draft workflow, adapts the snippet to an App-like proxy,
        parses file inputs, then delegates to WorkflowService.run_draft_workflow_node.

        :param snippet: CustomizedSnippet instance
        :param node_id: ID of the node to run
        :param user_inputs: User input values for the node
        :param account: Account initiating the run
        :param query: Optional query string
        :param files: Optional parsed file objects
        :return: WorkflowNodeExecutionModel with execution results
        :raises ValueError: If the snippet has no draft workflow
        """
        draft_workflow = self._snippets.get_draft_workflow(snippet=snippet)
        if not draft_workflow:
            raise ValueError("Workflow not initialized")

        app_proxy = cast(App, _SnippetAsApp(snippet))

        return self._workflows.run_draft_workflow_node(
            knowledge_retrieval=self._knowledge_retrieval,
            app_model=app_proxy,
            draft_workflow=draft_workflow,
            node_id=node_id,
            user_inputs=user_inputs,
            account=account,
            query=query,
            files=files,
        )

    def generate_single_iteration(
        self,
        snippet: CustomizedSnippet,
        user: Account | EndUser,
        node_id: str,
        args: Mapping[str, Any],
        streaming: bool = True,
    ) -> Mapping[str, Any] | Generator[str]:
        """
        Run a single iteration node in a snippet's draft workflow.

        Iteration nodes are container nodes that execute their sub-graph multiple
        times, producing many events. Therefore, this uses the full WorkflowAppGenerator
        pipeline with SSE streaming (unlike regular single-step node run).

        :param snippet: CustomizedSnippet instance
        :param user: Account or EndUser initiating the run
        :param node_id: ID of the iteration node to run
        :param args: Dict containing 'inputs' key with iteration input data
        :param streaming: Whether to stream the response (should be True)
        :return: SSE streaming generator
        :raises ValueError: If the snippet has no draft workflow
        """
        workflow = self._snippets.get_draft_workflow(snippet=snippet)
        if not workflow:
            raise ValueError("Workflow not initialized")

        app_proxy = cast(App, _SnippetAsApp(snippet))

        with self._sessions() as session:
            return WorkflowAppGenerator.convert_to_event_stream(
                WorkflowAppGenerator(
                    execution_driver=WorkflowRunAgg.run,
                    knowledge_retrieval=self._knowledge_retrieval,
                    repository_session_factory=self._sessions,
                ).single_iteration_generate(
                    app_model=app_proxy,
                    workflow=workflow,
                    node_id=node_id,
                    user=user,
                    execution_identity=build_workflow_execution_identity(user),
                    args=args,
                    streaming=streaming,
                    session=session,
                )
            )

    def generate_single_loop(
        self,
        snippet: CustomizedSnippet,
        user: Account | EndUser,
        node_id: str,
        args: Any,
        streaming: bool = True,
    ) -> Mapping[str, Any] | Generator[str]:
        """
        Run a single loop node in a snippet's draft workflow.

        Loop nodes are container nodes that execute their sub-graph repeatedly,
        producing many events. Therefore, this uses the full WorkflowAppGenerator
        pipeline with SSE streaming (unlike regular single-step node run).

        :param snippet: CustomizedSnippet instance
        :param user: Account or EndUser initiating the run
        :param node_id: ID of the loop node to run
        :param args: Pydantic model with 'inputs' attribute containing loop input data
        :param streaming: Whether to stream the response (should be True)
        :return: SSE streaming generator
        :raises ValueError: If the snippet has no draft workflow
        """
        workflow = self._snippets.get_draft_workflow(snippet=snippet)
        if not workflow:
            raise ValueError("Workflow not initialized")

        app_proxy = cast(App, _SnippetAsApp(snippet))

        with self._sessions() as session:
            return WorkflowAppGenerator.convert_to_event_stream(
                WorkflowAppGenerator(
                    execution_driver=WorkflowRunAgg.run,
                    knowledge_retrieval=self._knowledge_retrieval,
                    repository_session_factory=self._sessions,
                ).single_loop_generate(
                    app_model=app_proxy,
                    workflow=workflow,
                    node_id=node_id,
                    user=user,
                    execution_identity=build_workflow_execution_identity(user),
                    args=args,  # type: ignore[arg-type]
                    streaming=streaming,
                    session=session,
                )
            )

    @staticmethod
    def parse_files(
        workflow: Workflow,
        files: Sequence[Mapping[str, Any]] | None = None,
        *,
        file_upload_config_converter: _FileUploadConfigConverter = FileUploadConfigManager.convert,
    ) -> Sequence[File]:
        """
        Parse file mappings into File objects based on workflow configuration.

        Precondition: the converter accepts workflow feature config and files contain
            file-factory mapping payloads.
        Postcondition: Returns no files when uploads are disabled; otherwise delegates
            the provided mappings and converted config to the file factory.
        Failure: Converter and file-factory exceptions propagate unchanged.
        :param workflow: Workflow instance for file upload config
        :param files: Raw file mapping dicts
        :param file_upload_config_converter: Config converter dependency; defaults to
            the production file-upload config converter.
        :return: Parsed File objects
        """
        files = files or []
        file_extra_config = file_upload_config_converter(workflow.features_dict, False)
        if file_extra_config is None:
            return []
        return file_factory.build_from_mappings(
            mappings=files,
            tenant_id=workflow.tenant_id,
            config=file_extra_config,
            access_controller=_file_access_controller,
        )
