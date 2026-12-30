"""Execute host-pinned Workflow Tools in one Graphon engine."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.dsl.entities import DslCredentials
from graphon.engine import Engine
from graphon.enums import BuiltinNodeTypes
from graphon.file import File, FileTransferMethod, FileType
from graphon.graph import Graph
from graphon.nodes.document_extractor import DocumentExtractorNodeData
from graphon.nodes.llm import LLMNodeData
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.tool.entities import ToolNodeData
from graphon.nodes.tool_runtime_entities import ToolRuntimeHandle, ToolRuntimeParameter
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.init_params import InitParams
from graphon.variables.input_entities import VariableEntityType

from .constants import (
    ALL_TOOL_PROVIDER_TYPES,
    TEXT_INPUT_VARIABLE_TYPES,
    ToolProviderKind,
)
from .host_tool import ToolStream
from .node_factory import ModelStream, RunnerNodeFactory, create_node
from .nodes.workflow_tool import DifyWorkflowToolNode
from .tool_files import TextUpload, file_names
from .workflow_tool_container_handler import (
    WorkflowToolContainerHandler,
    WorkflowToolEventListenerFactory,
)
from .workflow_tool_container_types import WorkflowToolContainerPayload
from .workflow_tool_sources import discover_sources

type ReadText = Callable[[tuple[str, ...], str, str], str]


@dataclass(frozen=True)
class Source:
    app_id: str
    workflow_id: str
    version: str
    graph_config: dict[str, Any]
    root: str
    start: StartNodeData
    strict: bool = True

    @classmethod
    def parse(
        cls,
        app_id: str,
        workflow_id: str,
        version: str,
        dsl: bytes,
        *,
        strict: bool = True,
    ):
        """Check every graph before dispatch, even nodes on inactive branches."""
        document = json.loads(dsl)
        if not (app_id and workflow_id and version and document["kind"] == "graph"):
            raise ValueError("Invalid workflow identity")
        graph = document["graph"]
        nodes = graph["nodes"]
        if len({n["id"] for n in nodes}) != len(nodes):
            raise ValueError("Duplicate node")
        if strict:
            for node in nodes:
                data = node["data"]
                if data["type"] == BuiltinNodeTypes.TOOL:
                    tool = ToolNodeData.model_validate(data)
                    if (
                        tool.provider_type
                        not in {
                            ToolProviderKind.WORKFLOW,
                            ToolProviderKind.BUILTIN,
                            ToolProviderKind.PLUGIN,
                        }
                        or tool.credential_id
                        or tool.tool_configurations
                    ):
                        raise ValueError("Unsupported tool")
                elif data["type"] == BuiltinNodeTypes.LLM:
                    LLMNodeData.model_validate(data)
                elif data["type"] == BuiltinNodeTypes.DOCUMENT_EXTRACTOR:
                    DocumentExtractorNodeData.model_validate(data)
                elif data["type"] not in {BuiltinNodeTypes.START, BuiltinNodeTypes.END}:
                    raise ValueError("Unsupported bundled node")
        else:
            for node in nodes:
                data = node["data"]
                if data["type"] == BuiltinNodeTypes.TOOL:
                    tool = ToolNodeData.model_validate(data)
                    if tool.provider_type not in ALL_TOOL_PROVIDER_TYPES:
                        raise ValueError("Unsupported tool")
        (root,) = [n for n in nodes if n["data"]["type"] == BuiltinNodeTypes.START]
        start = StartNodeData.model_validate(root["data"])
        if strict:
            file_names(start)
            if any(
                v.type not in (TEXT_INPUT_VARIABLE_TYPES | {VariableEntityType.FILE})
                for v in start.variables
            ):
                raise ValueError("Unsupported input")
        return cls(
            app_id, workflow_id, version, graph, root["id"], start, strict=strict
        )

    def pool(self, inputs, run_id, grants, file_ref_factory=None, env_vars=None):
        """Only declared inputs and explicit system/env identities cross frames."""
        pool = VariablePool()
        pool.add(("sys", "workflow_run_id"), run_id)
        pool.add(("sys", "app_id"), self.app_id)
        pool.add(("sys", "workflow_id"), self.workflow_id)
        if isinstance(env_vars, dict):
            from graphon.variables import SecretVariable

            for k, v in env_vars.items():
                if isinstance(v, str) and v.startswith("__DIFY_SECRET_HANDLE__:"):
                    pool.add(("env", k), SecretVariable(id=k, name=k, value=v))
                else:
                    pool.add(("env", k), v)
        if inputs.keys() - {v.variable for v in self.start.variables}:
            raise ValueError("Unknown input")
        for variable in self.start.variables:
            value = inputs.get(variable.variable, variable.default)
            if value is None and not variable.required:
                continue
            if variable.type == VariableEntityType.FILE:
                if self.strict:
                    upload = TextUpload.model_validate(value)
                    file_id = str(upload.upload_file_id)
                    value = File(
                        file_type=FileType.DOCUMENT,
                        transfer_method=FileTransferMethod.LOCAL_FILE,
                        reference=file_id,
                        extension=".txt",
                        mime_type="text/plain",
                        size=grants[file_id],
                    )
                elif file_ref_factory is not None and isinstance(value, dict):
                    value = file_ref_factory.build_from_mapping(mapping=value)
            elif variable.type == VariableEntityType.FILE_LIST and not self.strict:
                if file_ref_factory is not None and isinstance(value, list):
                    value = [
                        file_ref_factory.build_from_mapping(mapping=item)
                        if isinstance(item, dict)
                        else item
                        for item in value
                    ]
            elif self.strict and (
                not isinstance(value, str)
                or (variable.required and not value)
                or (
                    variable.max_length is not None and len(value) > variable.max_length
                )
            ):
                raise ValueError("Invalid text input")
            pool.add((self.root, variable.variable), value)
        return pool


@dataclass(frozen=True)
class ToolRuntime:
    source: Source
    tool_configurations: dict[str, Any] | None = None

    def get_runtime(self, **kwargs):
        return ToolRuntimeHandle(raw=self.source)

    def get_runtime_parameters(self, *, tool_runtime):
        configured = self.tool_configurations or {}
        return [
            ToolRuntimeParameter(
                v.variable,
                v.required and v.variable not in configured,
            )
            for v in self.source.start.variables
        ]

    def build_workflow_tool_container_payload(
        self, *, tool_runtime, tool_parameters, inputs_for_log, workflow_call_depth
    ):
        from .host_tool import _encode_tool_param_value

        inputs = dict(self.tool_configurations or {})
        inputs.update(
            {k: v for k, v in tool_parameters.items() if v is not None or k not in inputs}
        )
        logged = dict(inputs_for_log)
        if self.source.strict:
            for name in file_names(self.source.start):
                if name in inputs:
                    file = inputs[name]
                    if (
                        not isinstance(file, File)
                        or file.transfer_method != FileTransferMethod.LOCAL_FILE
                    ):
                        raise ValueError("Expected a bound local file")
                    inputs[name] = {
                        "type": "document",
                        "transfer_method": "local_file",
                        "upload_file_id": file.related_id,
                    }
                    logged.pop(name, None)
        else:
            for k, val in list(inputs.items()):
                if isinstance(val, File) or (
                    isinstance(val, list) and any(isinstance(x, File) for x in val)
                ):
                    inputs[k] = _encode_tool_param_value(val)
                    logged.pop(k, None)
        return WorkflowToolContainerPayload(
            source_app_id=self.source.app_id,
            source_workflow_id=self.source.workflow_id,
            source_workflow_version=self.source.version,
            inputs=inputs,
            inputs_for_log=logged,
            call_depth=workflow_call_depth + 1,
        )


@dataclass(kw_only=True)
class BundleFactory(RunnerNodeFactory):
    providers: dict[str, Source]
    host: ModelStream
    read_text: ReadText

    def validate_node(self, node_config):
        req = self._node_request(node_config)
        kind = req.node_type
        if kind == "document-extractor":
            from .nodes.text_extractor import TextExtractor

            return TextExtractor.execution_type
        if kind == "tool" and req.data_payload.get("provider_type") == "workflow":
            return DifyWorkflowToolNode.execution_type
        return super().validate_node(node_config)

    def create_node(self, node_config):
        req = self._node_request(node_config)
        if req.node_type == "document-extractor":
            from .nodes.text_extractor import TextExtractor

            return create_node(
                node_class=TextExtractor,
                node_id=req.node_id,
                data=DocumentExtractorNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={
                    "read_text": partial(self.read_text, self.path, req.node_id)
                },
            )
        if (
            req.node_type != "tool"
            or req.data_payload.get("provider_type") != "workflow"
        ):
            return super().create_node(node_config)
        data = ToolNodeData.model_validate(req.data_payload)
        return create_node(
            node_class=DifyWorkflowToolNode,
            node_id=req.node_id,
            data=data,
            init_params=self.init_params,
            runtime_state=self.runtime_state,
            dependencies={
                "runtime": ToolRuntime(self.providers[data.provider_id]),
                "tool_file_manager": None,
            },
        )


def _factory(
    source,
    state,
    providers,
    path: tuple[str, ...],
    host: ModelStream,
    read_text: ReadText,
    tool_stream: ToolStream | None,
):
    """Bind a frame-local path. Sibling nodes never share mutable invocation state."""

    def invoke(request: rt.InvokeModelRequest):
        request.workflow_tool_path.extend(path)
        return host(request)

    return BundleFactory(
        graph_config=source.graph_config,
        runtime_state=state,
        init_params=InitParams(
            workflow_id=source.workflow_id,
            graph_config=source.graph_config,
            run_context={},
            call_depth=len(path),
        ),
        credentials=DslCredentials(),
        dependencies=[],
        providers=providers,
        path=path,
        host=host,
        tool_stream=tool_stream,
        read_text=read_text,
        invoke=invoke,
    )


class BundleHandler(WorkflowToolContainerHandler[Source]):
    def __init__(self, frames, *, providers, limit, run_id, listener, grants):
        super().__init__(
            frames,
            sources={s.workflow_id: s for s in providers.values()},
            event_listener_factory=listener,
        )
        self.providers = providers
        self.limit = limit
        self.run_id = run_id
        self.grants = grants

    @property
    def max_depth(self) -> int:
        return self.limit

    def _build_variable_pool(self, *, source, payload, **kwargs):
        if payload.system_files or source.version != payload.source_workflow_version:
            raise ValueError("Invalid child scope")
        return source.pool(payload.inputs, self.run_id, self.grants)

    def _build_factory(self, *, source, state, payload, parent_frame, run_state):
        """Derive scope from the actual caller rather than accepting a path in the payload."""
        parent = parent_frame.graph.node_factory
        if (
            not isinstance(parent, BundleFactory)
            or payload.call_depth != len(parent.path) + 1
        ):
            raise ValueError("Invalid Workflow Tool parent")
        return _factory(
            source,
            state,
            self.providers,
            (*parent.path, run_state.node_id),
            parent.host,
            parent.read_text,
            parent.tool_stream,
        )


class UnifiedWorkflowToolHandler(WorkflowToolContainerHandler[Source]):
    """Run pinned workflow tool subgraphs inside RunnerNodeFactory alongside arbitrary host tools and nodes."""

    def __init__(
        self,
        frames,
        *,
        providers,
        limit,
        run_id,
        listener,
        grants,
        file_ref_factory=None,
        child_envs=None,
    ):
        super().__init__(
            frames,
            sources={s.workflow_id: s for s in providers.values()},
            event_listener_factory=listener,
        )
        self.providers = providers
        self.limit = limit
        self.run_id = run_id
        self.grants = grants
        self.file_ref_factory = file_ref_factory
        self.child_envs = child_envs or {}

    @property
    def max_depth(self) -> int:
        return self.limit

    def _build_variable_pool(self, *, source, payload, **kwargs):
        if source.version != payload.source_workflow_version:
            raise ValueError("Invalid child scope")
        return source.pool(
            payload.inputs,
            self.run_id,
            self.grants,
            file_ref_factory=self.file_ref_factory,
            env_vars=self.child_envs.get(source.workflow_id),
        )

    def _build_factory(self, *, source, state, payload, parent_frame, run_state):
        from dataclasses import replace as dc_replace

        parent = parent_frame.graph.node_factory
        if (
            not isinstance(parent, RunnerNodeFactory)
            or payload.call_depth != len(parent.path) + 1
        ):
            raise ValueError("Invalid Workflow Tool parent")
        child_path = (*parent.path, run_state.node_id)
        base_caps = parent.capabilities
        base_invoke = base_caps.invoke

        def scoped_invoke(request: rt.InvokeModelRequest):
            assert base_invoke is not None
            request.workflow_tool_path.extend(child_path)
            return base_invoke(request)

        child_caps = dc_replace(
            base_caps,
            invoke=scoped_invoke if base_invoke is not None else None,
        )
        return RunnerNodeFactory(
            graph_config=source.graph_config,
            runtime_state=state,
            init_params=InitParams(
                workflow_id=source.workflow_id,
                graph_config=source.graph_config,
                run_context={},
                call_depth=len(child_path),
            ),
            credentials=DslCredentials(),
            dependencies=[],
            capabilities=child_caps,
            path=child_path,
        )


def bundle_engine(
    bundle: rt.RevisionBundle,
    app_id: str,
    run_id: str,
    inputs: dict,
    limit: int,
    invoke: ModelStream,
    listener: WorkflowToolEventListenerFactory[Source] | None,
    grants: dict[str, int],
    read_text: ReadText,
    tool_stream: ToolStream | None,
) -> Engine:
    """Require a complete, unambiguous closure before opening any child frames."""
    if not 1 <= limit <= 32 or len(bundle.workflow_tools) > 128:
        raise ValueError("Invalid workflow limits")
    root = Source.parse(app_id, bundle.revision_id, bundle.revision_id, bundle.dsl)
    providers = {
        key: Source.parse(t.app_id, t.workflow_id, t.version, t.dsl)
        for key, t in bundle.workflow_tools.items()
    }
    by_id: dict[str, Source] = {}
    for source in providers.values():
        if by_id.setdefault(source.workflow_id, source) != source:
            raise ValueError("Conflicting workflow templates")
    reachable = list(
        discover_sources(
            root.graph_config,
            pinned=(),
            resolve=lambda ids: [providers[i] for i in ids],
            allow_human_input=False,
        )
    )
    if len(reachable) != len(providers):
        raise ValueError("Unused workflow templates")
    state = RuntimeState(
        variable_pool=root.pool(inputs, run_id, grants),
        start_at=time.time(),
        workflow_id=root.workflow_id,
    )
    graph = Graph.init(
        graph_config=root.graph_config,
        node_factory=_factory(
            root, state, providers, (), invoke, read_text, tool_stream
        ),
        root_node_id=root.root,
    )
    return Engine(
        graph=graph,
        runtime_state=state,
        container_handler_factories=(
            partial(
                BundleHandler,
                providers=providers,
                limit=limit,
                run_id=run_id,
                listener=listener,
                grants=grants,
            ),
        ),
    )
