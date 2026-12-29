"""Published CE workflows only. Every request is scoped to a persisted owner chain."""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol, Self
from uuid import NAMESPACE_URL, UUID, uuid5

from dify_runner_core.capabilities import LOCAL_NODES
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError, model_validator

_object = TypeAdapter(dict[str, JsonValue])
_local_nodes = LOCAL_NODES
_code_languages = frozenset({"python3", "javascript"})
_http_methods = frozenset({"get", "head", "post", "put", "delete", "patch"})


class AppRuntimeError(Exception):
    """Messages are safe to return to the runner."""


class MissingPublicationError(AppRuntimeError):
    """No enabled publication or eligible actor in the admitted scope."""


class RunConflictError(AppRuntimeError):
    """A run identifier or terminal transition is already consumed."""


class UnsupportedWorkflowError(AppRuntimeError):
    """The published graph needs an unavailable adapter."""


class RuntimeExecutionError(AppRuntimeError):
    """Sanitized operational error from host sandbox, template, or HTTP proxy execution."""


class Terminal(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    PARTIAL_SUCCEEDED = "PARTIAL_SUCCEEDED"
    FAILED = "FAILED"
    STOPPED = "STOPPED"


class ChatMessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"


class CodeLanguageName(StrEnum):
    PYTHON3 = "python3"
    JAVASCRIPT = "javascript"


class NodeExecutionOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXCEPTION = "exception"


STANDALONE_PAUSE_KEY_PREFIX = "runner-pause/"


def is_standalone_pause_key(state_object_key: str) -> bool:
    """Only RuntimeHost can claim objects stored under the standalone checkpoint namespace."""
    return state_object_key.startswith(STANDALONE_PAUSE_KEY_PREFIX)


@dataclass(frozen=True)
class Revision:
    tenant_id: str
    app_id: str
    revision_id: str
    generation: int


@dataclass(frozen=True)
class Run:
    revision: Revision
    run_id: str
    end_user_id: str
    attempt_id: str = ""

    @property
    def task_id(self) -> str:
        """Keep standalone callbacks separate from Celery's independently allocated task IDs."""
        suffix = f":{self.attempt_id}" if self.attempt_id else ""
        return str(uuid5(NAMESPACE_URL, f"dify:runner:{self.run_id}:{self.revision.generation}{suffix}"))


@dataclass(frozen=True)
class RunnerOwner:
    """Runner instance identity recorded for a standalone attempt."""

    runner_id: str = ""
    endpoint: str = ""
    runner_epoch: int = 0


@dataclass(frozen=True)
class UsageSummary:
    """Aggregated token usage and cost settled on FinishRun."""

    total_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_price: str = "0"
    currency: str = "USD"


@dataclass(frozen=True)
class Result:
    status: Terminal
    outputs: str
    error: str
    usage: UsageSummary | None = None


@dataclass(frozen=True)
class ModelChunkData:
    """Structured model stream chunk carrying text, optional tool calls, and/or usage."""

    text: str = ""
    usage: dict[str, JsonValue] | None = None
    tool_calls: list[dict[str, JsonValue]] | None = None


@dataclass(frozen=True)
class ModerateResult:
    """Host moderation decision for workflow/chatflow inputs or outputs."""

    blocked: bool = False
    reason: str = ""
    replacement: str | None = None


class ChatModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str
    name: str
    mode: Literal["chat"]
    completion_params: dict[str, JsonValue] = {}
    runtime_options: dict[str, JsonValue] = Field(default_factory=dict)


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: ChatMessageRole
    content: str | list[dict[str, JsonValue]]


StreamModel = Callable[[Run, ChatModel, list[Message]], Iterator[str | ModelChunkData]]
CountTokensFn = Callable[[Run, ChatModel, list[Message]], int]
ModerateInputFn = Callable[[Run, str, dict[str, JsonValue]], ModerateResult]
ModerateOutputFn = Callable[[Run, str], ModerateResult]
ReadStorage = Callable[[str], Iterator[bytes]]

type ToolAllowlist = frozenset[tuple[str, str, str]]


@dataclass(frozen=True)
class CodeNodeSpec:
    """Host-validated Code node definition from an admitted workflow snapshot."""

    node_id: str
    language: CodeLanguageName
    code: str
    variable_names: frozenset[str]


@dataclass(frozen=True)
class TemplateNodeSpec:
    """Host-validated Template Transform node definition from an admitted workflow snapshot."""

    node_id: str
    template: str
    variable_names: frozenset[str]


@dataclass(frozen=True)
class HttpNodeSpec:
    """Host-validated HTTP Request node definition from an admitted workflow snapshot."""

    node_id: str
    method: str
    ssl_verify: bool


@dataclass(frozen=True)
class HttpProxyRequestData:
    """Bounded outbound HTTP request executed through the host SSRF policy."""

    method: str
    url: str
    headers: tuple[tuple[str, str], ...]
    body: bytes
    timeout: tuple[float, float, float]
    ssl_verify: bool
    max_retries: int


@dataclass(frozen=True)
class HttpProxyResponseData:
    """Bounded HTTP response returned to the standalone worker."""

    status_code: int
    headers: tuple[tuple[str, str], ...]
    body: bytes


type ExecuteCode = Callable[[Run, CodeLanguageName, str, dict[str, JsonValue]], dict[str, JsonValue]]
type RenderTemplate = Callable[[Run, str, dict[str, JsonValue]], str]
type HttpProxy = Callable[[Run, HttpProxyRequestData], HttpProxyResponseData]


class RetrievalSettings(BaseModel):
    """Multi-dataset retrieval settings including optional reranking."""

    model_config = ConfigDict(frozen=True)
    top_k: int = Field(default=4, ge=1, le=50)
    score_threshold: float | None = Field(default=None, ge=0, le=1)
    reranking_enable: bool = False
    reranking_model: dict[str, JsonValue] | None = None
    weights: dict[str, JsonValue] | None = None
    reranking_mode: str = "reranking_model"


class SingleRetrievalSettings(BaseModel):
    """Single-dataset model-routed retrieval settings."""

    model_config = ConfigDict(frozen=True)
    model: dict[str, JsonValue]
    top_k: int = Field(default=4, ge=1, le=50)
    score_threshold: float | None = Field(default=None, ge=0, le=1)


class KnowledgeSearch(BaseModel):
    """Host-only selectors and settings reconstructed from an admitted graph."""

    model_config = ConfigDict(frozen=True)
    node_id: str = Field(min_length=1, max_length=255)
    query_variable_selector: tuple[str, ...] = Field(min_length=2, max_length=4)
    dataset_ids: tuple[UUID, ...] = Field(min_length=1, max_length=32)
    multiple_retrieval_config: RetrievalSettings | None = None
    single_retrieval_config: SingleRetrievalSettings | None = None
    retrieval_mode: Literal["multiple", "single"] = "multiple"
    metadata_filtering_mode: Literal["disabled", "automatic", "manual"] = "disabled"
    metadata_filtering_conditions: dict[str, JsonValue] | None = None
    metadata_model_config: dict[str, JsonValue] | None = None
    strict_start_query: bool = False

    @property
    def effective_top_k(self) -> int:
        if self.retrieval_mode == "single" and self.single_retrieval_config is not None:
            return self.single_retrieval_config.top_k
        if self.multiple_retrieval_config is not None:
            return self.multiple_retrieval_config.top_k
        return 4

    def query(self, inputs: str) -> str:
        """Require the original nonblank text input, bounded before invoking the search adapter."""
        value = _object.validate_json(inputs).get(self.query_variable_selector[1])
        if not isinstance(value, str) or not value.strip() or len(value.encode()) > 16384:
            raise ValueError("Invalid knowledge query")
        return value


@dataclass(frozen=True)
class MetadataFieldData:
    """Dataset metadata field descriptor returned by ListMetadataFields."""

    id: str
    name: str
    type: str


@dataclass(frozen=True)
class StoredFileData:
    """Stored file descriptor returned by WriteToolFileStream or LoadRetrieverAttachments."""

    file_id: str
    name: str
    mime_type: str
    size_bytes: int


@dataclass(frozen=True)
class ToolOutputEvent:
    """Structured tool invocation event emitted by host tools."""

    event_type: str
    text: str = ""
    payload: dict[str, JsonValue] | None = None


type ListMetadataFieldsFn = Callable[[Run, str], list[MetadataFieldData]]
type LoadAttachmentsFn = Callable[[Run, list[str]], list[StoredFileData]]
type WriteToolFileFn = Callable[[Run, str, str, bytes], StoredFileData]


@dataclass(frozen=True)
class KnowledgeHit:
    """Public text and citation fields returned from host knowledge retrieval."""

    dataset_id: str
    document_id: str
    segment_id: str
    content: str
    score: float
    title: str
    dataset_name: str
    document_name: str
    data_source_type: str
    summary: str | None
    metadata: dict[str, JsonValue] | None = None


type RetrieveKnowledge = Callable[[Run, KnowledgeSearch, str], list[KnowledgeHit]]


def knowledge_node_spec(graph: str, node_id: str) -> KnowledgeSearch:
    """Extract and validate one knowledge-retrieval node from any workflow or chatflow graph."""
    try:
        doc = json.loads(graph)
        nodes = doc["nodes"]
        (node,) = (
            n
            for n in nodes
            if isinstance(n, dict) and n.get("id") == node_id and n.get("data", {}).get("type") == "knowledge-retrieval"
        )
        data = node["data"]
        starts = [n["id"] for n in nodes if isinstance(n, dict) and n.get("data", {}).get("type") == "start"]
        selector = tuple(data["query_variable_selector"])
        strict_start = len(nodes) == 3 and bool(starts) and selector[0] == starts[0]
        spec = KnowledgeSearch.model_validate({**data, "node_id": node_id, "strict_start_query": strict_start})
        if len(set(spec.dataset_ids)) != len(spec.dataset_ids):
            raise ValueError
        return spec
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UnsupportedWorkflowError("Unsupported knowledge retrieval node") from None


def knowledge_graph(graph: str) -> tuple[KnowledgeSearch, bytes]:
    """Validate Start → Retrieval → End and omit dataset identities and settings from the worker DSL."""
    try:
        doc = json.loads(graph)
        nodes = doc["nodes"]
        (start,) = (n for n in nodes if n["data"]["type"] == "start")
        (search,) = (n for n in nodes if n["data"]["type"] == "knowledge-retrieval")
        (end,) = (n for n in nodes if n["data"]["type"] == "end")
        s, k, e = start["id"], search["id"], end["id"]
        data = search["data"]
        spec = KnowledgeSearch.model_validate({**data, "node_id": k, "strict_start_query": True})
        (variable,) = start["data"]["variables"]
        outputs = end["data"]["outputs"]
        if (
            len(nodes) != 3
            or len({s, k, e}) != 3
            or len(doc["edges"]) != 2
            or {(a["source"], a["target"]) for a in doc["edges"]} != {(s, k), (k, e)}
            or variable["type"] not in ("text-input", "paragraph")
            or spec.query_variable_selector != (s, variable["variable"])
            or len(set(spec.dataset_ids)) != len(spec.dataset_ids)
            or data.get("version", "1") != "1"
            or data.get("query_attachment_selector")
            or data.get("vision", {}).get("enabled")
            or data.get("error_strategy")
            or data.get("retry_config", {}).get("retry_enabled")
            or not outputs
            or any(o["value_selector"] != [k, "result"] for o in outputs)
        ):
            raise ValueError
        projected = {
            "nodes": [
                {
                    "id": s,
                    "data": {
                        "type": "start",
                        "title": "Start",
                        "variables": [
                            {
                                key: value
                                for key, value in variable.items()
                                if key in {"variable", "type", "label", "required", "max_length"}
                            }
                        ],
                    },
                },
                {
                    "id": k,
                    "data": {
                        "type": "knowledge-retrieval",
                        "title": "Knowledge Retrieval",
                        "query_variable_selector": spec.query_variable_selector,
                    },
                },
                {
                    "id": e,
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": o["variable"], "value_selector": [k, "result"]} for o in outputs],
                    },
                },
            ],
            "edges": [{"source": s, "target": k}, {"source": k, "target": e}],
        }
        return spec, json.dumps({"kind": "graph", "graph": projected}, sort_keys=True, allow_nan=False).encode()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UnsupportedWorkflowError("Unsupported knowledge retrieval graph") from None


class TextTool(BaseModel):
    """Host-resolved tool specification. Provider credentials stay strictly in the host."""

    model_config = ConfigDict(frozen=True)
    source_app_id: str = Field(min_length=1)
    node_id: str = Field(min_length=1, max_length=255)
    provider_type: str = Field(pattern="^(builtin|plugin|api|mcp)$")
    provider_id: str = Field(min_length=1, max_length=255)
    tool_name: str = Field(min_length=1, max_length=255)
    bindings: dict[str, str] = Field(default_factory=dict, max_length=64)
    credential_id: str | None = None
    tool_configurations: dict[str, JsonValue] = Field(default_factory=dict)
    allow_dynamic_params: bool = False

    def arguments(self, inputs: str) -> dict[str, str]:
        """Rebuild arguments from the admitted root inputs; reject absent or non-text values."""
        values = TypeAdapter(dict[str, str]).validate_json(inputs)
        if not set(self.bindings.values()) <= values.keys():
            raise ValueError("Missing tool input")
        return {key: values[name] for key, name in self.bindings.items()}


type StreamTool = Callable[[Run, TextTool, dict[str, JsonValue]], Iterator[str | ToolOutputEvent]]


_HOSTED_TOOL_PROVIDER_TYPES = frozenset({"builtin", "plugin", "api", "mcp"})


def tool_node_spec(graph: str, node_id: str, source_app_id: str) -> TextTool:
    """Resolve any non-workflow tool node (builtin, plugin, api, mcp) from the saved graph."""
    try:
        doc = json.loads(graph)
        (node,) = (
            n
            for n in doc["nodes"]
            if isinstance(n, dict) and n.get("id") == node_id and n.get("data", {}).get("type") == "tool"
        )
        data = node["data"]
        provider_type = data["provider_type"]
        if provider_type not in _HOSTED_TOOL_PROVIDER_TYPES:
            raise ValueError
        if (data.get("credential_source") or "workspace") != "workspace":
            raise UnsupportedWorkflowError("Non-workspace tool credential source is unsupported")
        configs = data.get("tool_configurations")
        return TextTool(
            source_app_id=source_app_id,
            node_id=node_id,
            provider_type=provider_type,
            provider_id=str(data["provider_id"]),
            tool_name=str(data["tool_name"]),
            credential_id=data.get("credential_id") or None,
            tool_configurations=configs if isinstance(configs, dict) else {},
            allow_dynamic_params=True,
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UnsupportedWorkflowError("Unsupported tool node") from None


def text_tool(graph: str, allowed: ToolAllowlist, source_app_id: str) -> tuple[TextTool, bytes]:
    """Validate a linear Start → read-only Tool → End publication and export only execution fields.

    Reject unsupported bindings and authentication before a worker can select a provider.
    """
    try:
        doc = json.loads(graph)
        nodes = doc["nodes"]
        (start,) = (n for n in nodes if n["data"]["type"] == "start")
        (tool,) = (n for n in nodes if n["data"]["type"] == "tool")
        (end,) = (n for n in nodes if n["data"]["type"] == "end")
        s, t, e = start["id"], tool["id"], end["id"]
        data = tool["data"]
        if (
            len(nodes) != 3
            or len({s, t, e}) != 3
            or len(doc["edges"]) != 2
            or {(edge["source"], edge["target"]) for edge in doc["edges"]} != {(s, t), (t, e)}
            or (data["provider_type"], data["provider_id"], data["tool_name"]) not in allowed
            or data.get("credential_source", "workspace") != "workspace"
            or data.get("credential_id")
            or data.get("tool_configurations")
            or data.get("error_strategy")
            or data.get("retry_config", {}).get("retry_enabled")
            or data.get("version", "1") != "1"
        ):
            raise ValueError
        variables = start["data"]["variables"]
        names = {v["variable"] for v in variables if v["type"] in ("text-input", "paragraph")}
        if len(names) != len(variables):
            raise ValueError
        bindings: dict[str, str] = {}
        for key, binding in data["tool_parameters"].items():
            selector = binding["value"]
            if (
                binding["type"] != "variable"
                or not isinstance(selector, list)
                or len(selector) != 2
                or selector[0] != s
                or selector[1] not in names
            ):
                raise ValueError
            bindings[key] = selector[1]
        spec = TextTool(
            source_app_id=source_app_id,
            node_id=t,
            provider_type=data["provider_type"],
            provider_id=data["provider_id"],
            tool_name=data["tool_name"],
            bindings=bindings,
        )
        outputs = end["data"]["outputs"]
        if not outputs or any(o["value_selector"] != [t, "text"] for o in outputs):
            raise ValueError
        projected = {
            "type": "tool",
            "title": spec.tool_name,
            "provider_type": spec.provider_type,
            "provider_id": spec.provider_id,
            "provider_name": spec.provider_id,
            "tool_name": spec.tool_name,
            "tool_label": spec.tool_name,
            "tool_configurations": {},
            "tool_parameters": {k: {"type": "variable", "value": [s, v]} for k, v in bindings.items()},
        }
        exported = {
            "nodes": [
                {
                    "id": s,
                    "data": {
                        "type": "start",
                        "title": "Start",
                        "variables": [
                            {
                                k: v
                                for k, v in var.items()
                                if k in {"variable", "type", "label", "required", "max_length"}
                            }
                            for var in variables
                        ],
                    },
                },
                {"id": t, "data": projected},
                {
                    "id": e,
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": o["variable"], "value_selector": [t, "text"]} for o in outputs],
                    },
                },
            ],
            "edges": [{"source": s, "target": t}, {"source": t, "target": e}],
        }
        return spec, json.dumps({"kind": "graph", "graph": exported}, sort_keys=True, allow_nan=False).encode()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UnsupportedWorkflowError("Unsupported text tool publication") from None


class NodeResult(BaseModel):
    """Terminal node metadata plus optional bounded execution details for Studio run tracing."""

    execution_id: str = Field(min_length=1, max_length=255)
    node_id: str = Field(min_length=1, max_length=255)
    status: NodeExecutionOutcome
    index: int = Field(ge=1, le=2**31 - 1)
    parent_execution_id: str = Field(default="", max_length=255)
    source_workflow_id: str = Field(default="", max_length=36)
    workflow_tool_invocation_id: str = Field(default="", max_length=255)
    detail: dict[str, JsonValue] | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def validate_origin(self) -> Self:
        """Require a complete child identity or none; a child cannot be its own parent."""
        origin = (self.parent_execution_id, self.source_workflow_id, self.workflow_tool_invocation_id)
        if (any(origin) and not all(origin)) or self.parent_execution_id == self.execution_id:
            raise ValueError("Invalid child identity")
        return self


@dataclass(frozen=True)
class Upload:
    file_id: str
    key: str
    size: int
    filename: str = ""
    mime_type: str = ""
    extension: str = ""


@dataclass(frozen=True)
class ToolTemplate:
    app_id: str
    workflow_id: str
    version: str
    dsl: bytes


@dataclass(frozen=True)
class Publication:
    dsl: bytes
    tools: dict[str, ToolTemplate]


@dataclass(frozen=True)
class LocalPause:
    """Host-private storage reference and the immutable revision selected by the paused run."""

    key: str
    graph: str


@dataclass(frozen=True)
class ApprovalOutcome:
    """Only frozen text, submitted editable inputs, and a settled action or timeout cross the host boundary."""

    node_id: str
    execution_id: str
    content: str
    action_id: str = ""
    action_title: str = ""
    timeout_unix: int | None = None
    form_data: dict[str, JsonValue] | None = None


@dataclass(frozen=True)
class StandaloneResume:
    """Bounded scheduling snapshot and the new owner of the running attempt."""

    run: Run
    checkpoint: bytes
    last_seq: int
    publication: Publication
    approval: ApprovalOutcome | None = None


@dataclass(frozen=True)
class ChatTurn:
    """One persisted conversation turn returned to the standalone worker for chat history."""

    message_id: str
    query: str
    answer: str
    metadata: str = "{}"


@dataclass(frozen=True)
class StartRunData:
    """Host-authorized context returned when starting a standalone run."""

    environment: bytes
    publication: Publication
    uploads: list[Upload]
    system_variables: bytes = b"{}"
    conversation_id: str = ""
    message_id: str = ""
    conversation_variables: bytes = b"{}"
    history: tuple[ChatTurn, ...] = ()


class RuntimeStore(Protocol):
    def pause(
        self, run: Run, checkpoint: bytes, last_seq: int, node_id: str, *, trigger_delivery_id: str = ""
    ) -> tuple[str, str]:
        """Persist the pause and return its ID plus the host-created form ID, empty for scheduling."""
        ...

    def claim_pause(
        self, run: Run, pause_id: str, pause_type: str, owner: RunnerOwner | None = None
    ) -> StandaloneResume:
        """Claim a paused snapshot once, fencing the previous writer before returning state."""
        ...

    def cancel_pause(self, run: Run, pause_id: str) -> None:
        """Stop only the exact pending pause, leaving other attempts untouched."""
        ...

    def local_pause(self, run: Run, task_id: str, pause_id: str) -> LocalPause:
        """Resolve a live embedded pause without claiming it or following a newer publication."""
        ...

    def active_search(self, run: Run, node_id: str = "") -> tuple[KnowledgeSearch, str | None]:
        """Recheck active ownership and all application dataset bindings before returning the frozen query."""
        ...

    def active_tool(self, run: Run, path: tuple[str, ...], node_id: str = "") -> tuple[TextTool, dict[str, str] | None]:
        """Return the admitted tool and optional bound arguments for a live standalone owner, or deny."""
        ...

    def extractor_file(self, run: Run, path: tuple[str, ...], node_id: str, file_id: str) -> Upload:
        """Return a named upload only for a live, authorized extractor or run file binding."""
        ...

    def verify_dataset_binding(self, run: Run, dataset_id: str) -> None:
        """Verify that dataset_id is tenant-owned and bound to the active run's application."""
        ...

    def publication(self, revision: Revision) -> Publication:
        """Load an enabled root and its previously authorized dependencies."""
        ...

    def save_nodes(self, run: Run, nodes: list[NodeResult]) -> None: ...
    def load_nodes(self, run: Run, after: int, limit: int) -> list[NodeResult]: ...
    def uploads(self, run: Run, task_id: str, file_ids: list[str]) -> list[Upload]: ...
    def active_graph(self, run: Run, *, local_task_id: str | None, tool_path: tuple[str, ...]) -> str:
        """Return an owned active root or an authorized child reached through its pinned Tool nodes."""
        ...

    def graph(self, revision: Revision, end_user_id: str | None) -> str:
        """Read only the owner's current API-enabled publication."""
        ...

    def start(
        self,
        run: Run,
        inputs: str,
        owner: RunnerOwner | None = None,
        *,
        conversation_id: str = "",
        parent_message_id: str = "",
        query: str = "",
        execution_mode: str = "",
        root_node_id: str = "",
        invoke_from: str = "",
        trigger_delivery_id: str = "",
    ) -> StartRunData:
        """Recheck publication/draft and actor, insert once and return environment JSON, system vars, and graphs."""
        ...

    def load_draft_variables(self, run: Run, node_ids: list[str]) -> dict[str, dict[str, JsonValue]]:
        """Load persisted Studio draft variables for the requested node IDs (or all nodes when empty)."""
        ...

    def save_draft_variables(self, run: Run, variables_by_node: dict[str, dict[str, JsonValue]]) -> None:
        """Persist Studio draft node outputs for subsequent single-node or draft debug runs."""
        ...

    def update_conversation_variable(
        self, run: Run, conversation_id: str, variable_name: str, value: JsonValue
    ) -> None:
        """Update one persisted conversation variable for an active chatflow run."""
        ...

    def save_chat_message(
        self, run: Run, conversation_id: str, message_id: str, answer: str, metadata: str = "{}"
    ) -> None:
        """Persist the final assistant answer for an active chatflow run."""
        ...

    def load_conversation_history(
        self, run: Run, conversation_id: str, before_message_id: str = "", limit: int = 20
    ) -> list[ChatTurn]:
        """Return recent chronological turns for an active chatflow run's conversation."""
        ...

    def finish(self, run: Run, result: Result, *, trigger_delivery_id: str = "") -> None:
        """Conditionally settle the owner's RUNNING record once; reject conflicting terminal writes."""
        ...


_MODEL_NODE_TYPES = frozenset({"llm", "question-classifier", "parameter-extractor"})


def chat_model(config: dict[str, JsonValue]) -> ChatModel:
    """Validate static chat model configuration (supports text, vision, memory, and structured output)."""
    try:
        model = ChatModel.model_validate(config["model"])
    except (KeyError, ValidationError):
        raise UnsupportedWorkflowError("Unsupported chat model") from None
    if not model.provider or not model.name or "{{" in json.dumps(model.completion_params):
        raise UnsupportedWorkflowError("Static chat model required")
    return model


def selected_model(graph: str, node_id: str) -> ChatModel:
    """Select the model exclusively from the admitted graph (LLM, QuestionClassifier, or ParameterExtractor)."""
    nodes = _object.validate_json(graph).get("nodes")
    if isinstance(nodes, list):
        for node in nodes:
            if isinstance(node, dict) and node.get("id") == node_id:
                config = node.get("data")
                if isinstance(config, dict) and config.get("type") in _MODEL_NODE_TYPES:
                    return chat_model(config)
    raise MissingPublicationError("Model node unavailable")


def _declared_variable_names(raw: object) -> frozenset[str]:
    if raw is None:
        return frozenset()
    if not isinstance(raw, list):
        raise UnsupportedWorkflowError("Invalid node variables")
    names: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("variable"), str) or not entry["variable"]:
            raise UnsupportedWorkflowError("Invalid node variable selector")
        names.add(entry["variable"])
    return frozenset(names)


def _validate_code_config(node_id: str, config: dict[str, JsonValue]) -> CodeNodeSpec:
    language = config.get("code_language")
    code = config.get("code")
    if not isinstance(language, str) or language not in _code_languages or not isinstance(code, str) or not code:
        raise UnsupportedWorkflowError("Unsupported code node")
    return CodeNodeSpec(
        node_id=node_id,
        language=CodeLanguageName(language),
        code=code,
        variable_names=_declared_variable_names(config.get("variables")),
    )


def _validate_template_config(node_id: str, config: dict[str, JsonValue]) -> TemplateNodeSpec:
    template = config.get("template")
    if not isinstance(template, str):
        raise UnsupportedWorkflowError("Unsupported template node")
    return TemplateNodeSpec(
        node_id=node_id,
        template=template,
        variable_names=_declared_variable_names(config.get("variables")),
    )


def _validate_http_config(node_id: str, config: dict[str, JsonValue]) -> HttpNodeSpec:
    method = config.get("method")
    auth = config.get("authorization")
    raw_ssl_verify = config.get("ssl_verify")
    ssl_verify = True if raw_ssl_verify is None else raw_ssl_verify
    if not isinstance(method, str) or method.lower() not in _http_methods:
        raise UnsupportedWorkflowError("Unsupported HTTP method")
    if isinstance(auth, dict) and auth.get("type", "no-auth") != "no-auth":
        raise UnsupportedWorkflowError("Authenticated HTTP nodes require host secret resolution")
    if not isinstance(ssl_verify, bool):
        raise UnsupportedWorkflowError("Invalid HTTP SSL verify flag")
    return HttpNodeSpec(node_id=node_id, method=method.lower(), ssl_verify=ssl_verify)


def _find_node_config(graph: str, node_id: str, expected_type: str) -> dict[str, JsonValue]:
    nodes = _object.validate_json(graph).get("nodes")
    if isinstance(nodes, list):
        for node in nodes:
            if isinstance(node, dict) and node.get("id") == node_id:
                config = node.get("data")
                if isinstance(config, dict) and config.get("type") == expected_type:
                    return config
    raise MissingPublicationError(f"Node unavailable: {expected_type}")


def code_node_spec(graph: str, node_id: str) -> CodeNodeSpec:
    """Resolve one Code node from the active run's saved graph."""
    return _validate_code_config(node_id, _find_node_config(graph, node_id, "code"))


def template_node_spec(graph: str, node_id: str) -> TemplateNodeSpec:
    """Resolve one Template Transform node from the active run's saved graph."""
    return _validate_template_config(node_id, _find_node_config(graph, node_id, "template-transform"))


def http_node_spec(graph: str, node_id: str) -> HttpNodeSpec:
    """Resolve one HTTP Request node from the active run's saved graph."""
    return _validate_http_config(node_id, _find_node_config(graph, node_id, "http-request"))


@dataclass(frozen=True)
class RuntimePolicy:
    """Single admission policy shared by backend selection, publication loading, and RuntimeHost."""

    allow_tools: bool = False
    allow_uploads: bool = False
    read_only_tools: frozenset[tuple[str, str, str]] = frozenset()
    allow_knowledge: bool = False
    allow_human_input: bool = False
    allow_sandbox: bool = False
    allow_http: bool = False


def published_dsl(
    graph: str,
    *,
    policy: RuntimePolicy | None = None,
    allow_sandbox: bool = False,
    allow_http: bool = False,
) -> bytes:
    """Export admitted workflow nodes and edges, excluding host variables and provider secrets."""
    effective_sandbox = policy.allow_sandbox if policy is not None else allow_sandbox
    effective_http = policy.allow_http if policy is not None else allow_http
    effective_knowledge = policy.allow_knowledge if policy is not None else False
    effective_tools = policy.allow_tools if policy is not None else False
    effective_uploads = policy.allow_uploads if policy is not None else False
    effective_human_input = policy.allow_human_input if policy is not None else False
    try:
        data = _object.validate_json(graph)
    except ValidationError:
        raise UnsupportedWorkflowError("Invalid graph") from None
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise UnsupportedWorkflowError("Missing nodes")
    exported_nodes: list[object] = []
    for node in nodes:
        if isinstance(node, dict) and node.get("type") == "custom-note":
            continue
        node_id = node.get("id") if isinstance(node, dict) else None
        config = node.get("data") if isinstance(node, dict) else None
        kind = config.get("type") if isinstance(config, dict) else None
        if kind in _MODEL_NODE_TYPES and isinstance(config, dict):
            model = chat_model(config)
            config["model"] = {"name": model.name, "provider": model.provider, "mode": model.mode}
        elif kind == "code" and effective_sandbox and isinstance(config, dict) and isinstance(node_id, str):
            _validate_code_config(node_id, config)
        elif (
            kind == "template-transform" and effective_sandbox and isinstance(config, dict) and isinstance(node_id, str)
        ):
            _validate_template_config(node_id, config)
        elif kind == "http-request" and effective_http and isinstance(config, dict) and isinstance(node_id, str):
            _validate_http_config(node_id, config)
        elif (
            kind == "knowledge-retrieval"
            and effective_knowledge
            and isinstance(config, dict)
            and isinstance(node_id, str)
        ):
            spec = knowledge_node_spec(graph, node_id)
            node = {
                "id": node_id,
                "data": {
                    "type": "knowledge-retrieval",
                    "title": config.get("title") or "Knowledge Retrieval",
                    "query_variable_selector": list(spec.query_variable_selector),
                },
            }
        elif (
            kind == "tool"
            and effective_tools
            and isinstance(config, dict)
            and isinstance(node_id, str)
            and config.get("provider_type") in _HOSTED_TOOL_PROVIDER_TYPES
        ):
            if (config.get("credential_source") or "workspace") != "workspace":
                raise UnsupportedWorkflowError("Non-workspace tool credential source is unsupported")
            projected_tool: dict[str, JsonValue] = {
                k: v
                for k, v in config.items()
                if k
                in {
                    "type",
                    "title",
                    "version",
                    "provider_type",
                    "provider_id",
                    "provider_name",
                    "tool_name",
                    "tool_label",
                    "tool_parameters",
                    "tool_node_version",
                    "error_strategy",
                    "default_value",
                    "retry_config",
                }
            }
            projected_tool["tool_configurations"] = {}
            node = {"id": node_id, "data": projected_tool}
        elif (
            kind == "human-input"
            and effective_human_input
            and isinstance(config, dict)
            and isinstance(node_id, str)
            and config.get("version") == "2"
        ):
            node = {
                "id": node_id,
                "data": {
                    "type": "human-input",
                    "title": config.get("title") or "Human Input",
                    "version": "2",
                },
            }
        elif (
            kind == "document-extractor" and effective_uploads and isinstance(config, dict) and isinstance(node_id, str)
        ):
            if not isinstance(config.get("variable_selector"), list) or len(config["variable_selector"]) < 2:
                raise UnsupportedWorkflowError("Invalid document extractor selector")
        elif kind == "trigger-webhook" and isinstance(config, dict) and isinstance(node_id, str):
            projected_webhook: dict[str, JsonValue] = {
                k: v
                for k, v in config.items()
                if k
                in {
                    "type",
                    "title",
                    "version",
                    "method",
                    "content_type",
                    "headers",
                    "params",
                    "body",
                    "async_mode",
                    "status_code",
                    "response_body",
                    "timeout",
                }
            }
            node = {"id": node_id, "data": projected_webhook}
        elif kind == "trigger-schedule" and isinstance(config, dict) and isinstance(node_id, str):
            projected_schedule: dict[str, JsonValue] = {
                k: v
                for k, v in config.items()
                if k
                in {
                    "type",
                    "title",
                    "version",
                    "mode",
                    "frequency",
                    "cron_expression",
                    "visual_config",
                    "timezone",
                }
            }
            node = {"id": node_id, "data": projected_schedule}
        elif kind == "trigger-plugin" and isinstance(config, dict) and isinstance(node_id, str):
            projected_plugin: dict[str, JsonValue] = {
                k: v
                for k, v in config.items()
                if k
                in {
                    "type",
                    "title",
                    "version",
                    "plugin_id",
                    "provider_id",
                    "event_name",
                    "subscription_id",
                    "plugin_unique_identifier",
                    "event_parameters",
                }
            }
            node = {"id": node_id, "data": projected_plugin}
        elif not isinstance(kind, str) or kind not in _local_nodes:
            raise UnsupportedWorkflowError("Unsupported node")
        exported_nodes.append(node)
    if not exported_nodes:
        raise UnsupportedWorkflowError("Missing nodes")
    return json.dumps({"kind": "graph", "graph": {"nodes": exported_nodes, "edges": data.get("edges", [])}}).encode()
