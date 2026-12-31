"""Published CE workflows only. Every request is scoped to a persisted owner chain."""

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Self, cast
from uuid import NAMESPACE_URL, UUID, uuid5

from dify_runner_core.capabilities import LOCAL_NODES
from dify_runner_core.constants import (
    AGENT_LOOP_NODE_TYPE,
    AGENT_SANDBOX_PROVIDER_ID,
    AGENT_V2_EDITOR_NODE_TYPE,
    CUSTOM_NOTE_NODE_TYPE,
    ENV_VARIABLE_NAMESPACE,
    EXTERNAL_TOOL_PROVIDER_TYPES,
    INTENT_EXECUTOR_NODE_TYPE,
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    MODEL_NODE_TYPES,
    TEXT_INPUT_VARIABLE_TYPES,
    CredentialSource,
    EnvVarValueType,
    HttpApiKeyAuthType,
    HttpAuthMode,
    MetadataFilteringMode,
    RetrievalMode,
    ToolProviderKind,
)
from dify_runner_core.triggers import (
    TRIGGER_PLUGIN_NODE_TYPE,
    TRIGGER_SCHEDULE_NODE_TYPE,
    TRIGGER_WEBHOOK_NODE_TYPE,
)
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError, model_validator

from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.model_runtime.entities.llm_entities import LLMMode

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
    TOOL = "tool"


class CodeLanguageName(StrEnum):
    PYTHON3 = "python3"
    JAVASCRIPT = "javascript"


class NodeExecutionOutcome(StrEnum):
    SUCCEEDED = WorkflowNodeExecutionStatus.SUCCEEDED
    FAILED = WorkflowNodeExecutionStatus.FAILED
    EXCEPTION = WorkflowNodeExecutionStatus.EXCEPTION


STANDALONE_PAUSE_KEY_PREFIX = "runner-pause/"
SECRET_HANDLE_PREFIX = "__DIFY_SECRET_HANDLE__:"
SECRET_HANDLE_SUFFIX = "__"
_ENV_TEMPLATE_RE = re.compile(r"\{\{#env\.([a-zA-Z0-9_]+)#\}\}")
_ANY_TEMPLATE_RE = re.compile(r"\{\{#([^#]+)#\}\}")
_MIN_REDACT_SECRET_LEN = 4


def is_standalone_pause_key(state_object_key: str) -> bool:
    """Only RuntimeHost can claim objects stored under the standalone checkpoint namespace."""
    return state_object_key.startswith(STANDALONE_PAUSE_KEY_PREFIX)


def is_supported_agent_v2_node(config: Mapping[str, object]) -> bool:
    """Identify native and external Agent V2 nodes eligible for standalone preview."""
    raw_type = config.get("type")
    if raw_type not in (BuiltinNodeTypes.AGENT, AGENT_V2_EDITOR_NODE_TYPE):
        return False
    if str(config.get("version") or "") != "2":
        return False
    return config.get("agent_node_kind") in ("dify_agent", "external_a2a")


def is_supported_agent_node(config: Mapping[str, object]) -> bool:
    """Historical plugin strategies may carry version 2 without a V2 discriminator."""
    return is_supported_agent_v2_node(config) or (
        config.get("type") == BuiltinNodeTypes.AGENT
        and config.get("agent_node_kind") is None
        and str(config.get("version", "1")) in ("1", "2")
        and isinstance(config.get("agent_strategy_name"), str)
        and bool(config["agent_strategy_name"])
        and isinstance(config.get("agent_parameters", {}), Mapping)
    )


def _plugin_selectors(value: object) -> list[list[str]]:
    """Project variable references, including nested tool bindings, without exporting strategy settings."""
    if isinstance(value, str):
        return _extract_template_selectors(value)
    if isinstance(value, Mapping):
        selector = value.get("value")
        if (
            value.get("type") == "variable"
            and isinstance(selector, list)
            and len(selector) >= 2
            and all(isinstance(part, str) for part in selector)
        ):
            return [selector[:2]]
        return [ref for item in value.values() for ref in _plugin_selectors(item)]
    if isinstance(value, list):
        return [ref for item in value for ref in _plugin_selectors(item)]
    return []


def _extract_template_selectors(text: str) -> list[list[str]]:
    selectors: list[list[str]] = []
    for ref in _ANY_TEMPLATE_RE.findall(text):
        parts = [p.strip() for p in ref.split(".") if p.strip()]
        if len(parts) >= 2:
            selectors.append(parts)
    # Also capture Dify prompt editor workflow-variable mentions if encoded as data-id="node.var"
    for match in re.findall(r'data-(?:workflow-variable|id)="([^"]+)"', text):
        parts = [p.strip() for p in match.split(".") if p.strip()]
        if len(parts) >= 2:
            selectors.append(parts)
    deduped: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for s in selectors:
        key = (s[0], s[1])
        if key not in seen:
            seen.add(key)
            deduped.append([s[0], s[1]])
    return deduped


def is_standalone_pausable_graph(graph_json: str, *, env_vars_json: str = "", allow_human_input: bool = True) -> bool:
    """Single source of truth for HITL v2 standalone pausability shared by admission, publication, and pause/resume."""
    if not allow_human_input:
        return False
    try:
        json.loads(env_vars_json or "{}")
        doc = json.loads(graph_json)
    except (TypeError, ValueError):
        return False
    if not isinstance(doc, Mapping):
        return False
    raw_nodes = doc.get("nodes")
    raw_edges = doc.get("edges", [])
    if not isinstance(raw_nodes, list) or not isinstance(raw_edges, list):
        return False
    nodes = [n for n in raw_nodes if isinstance(n, dict) and n.get("type") != CUSTOM_NOTE_NODE_TYPE]
    hi_nodes: list[dict[str, JsonValue]] = []
    for node in nodes:
        data = node.get("data")
        if not isinstance(data, dict):
            return False
        if data.get("type") == BuiltinNodeTypes.HUMAN_INPUT:
            hi_nodes.append(node)
    if not 1 <= len(hi_nodes) <= 32:
        return False
    for hi_node in hi_nodes:
        hi_data = hi_node.get("data")
        if not isinstance(hi_data, dict):
            return False
        if hi_data.get("version") != "2":
            return False
        user_actions = hi_data.get("user_actions")
        if not isinstance(user_actions, list) or not 1 <= len(user_actions) <= 8:
            return False
        action_ids: set[str] = set()
        for act in user_actions:
            if not isinstance(act, dict) or not isinstance(act.get("id"), str) or not act["id"]:
                return False
            action_ids.add(act["id"])
        if len(action_ids) != len(user_actions) or "__timeout" in action_ids:
            return False
        form_content = hi_data.get("form_content", "")
        if not isinstance(form_content, str) or len(form_content.encode()) > 65536:
            return False
        timeout_val = hi_data.get("timeout", 3)
        if not isinstance(timeout_val, int) or isinstance(timeout_val, bool) or not 1 <= timeout_val <= 365:
            return False
        # Reject legacy v1 delivery_methods; v2 uses recipients_spec + debug_mode.
        if hi_data.get("delivery_methods"):
            return False
        recipients = hi_data.get("recipients_spec")
        if recipients is not None:
            if not isinstance(recipients, list):
                return False
            for rec in recipients:
                if not isinstance(rec, dict) or not isinstance(rec.get("type"), str) or not rec["type"]:
                    return False
    return True


def secret_handle(hmac_key: str, run_id: str, var_name: str) -> str:
    """Derive a per-run unforgeable opaque handle so secret plaintext never leaves the host."""
    digest = hmac.new(hmac_key.encode(), f"{run_id}:{var_name}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{SECRET_HANDLE_PREFIX}{digest}{SECRET_HANDLE_SUFFIX}"


def expand_secret_handles(text: str, handle_to_plain: Mapping[str, str]) -> str:
    """Replace only valid handles belonging to the active run with host-decrypted plaintext."""
    if not handle_to_plain or SECRET_HANDLE_PREFIX not in text:
        return text
    result = text
    for handle, plain in handle_to_plain.items():
        if handle in result:
            result = result.replace(handle, plain)
    return result


def expand_secret_handles_in_json(obj: JsonValue, handle_to_plain: Mapping[str, str]) -> JsonValue:
    """Recursively expand per-run secret handles inside structured host RPC inputs."""
    if not handle_to_plain:
        return obj
    if isinstance(obj, str):
        return expand_secret_handles(obj, handle_to_plain)
    if isinstance(obj, list):
        return [expand_secret_handles_in_json(item, handle_to_plain) for item in obj]
    if isinstance(obj, dict):
        return {k: expand_secret_handles_in_json(v, handle_to_plain) for k, v in obj.items()}
    return obj


def redact_secrets_to_handles(text: str, plain_to_handle: Mapping[str, str]) -> str:
    """Replace any known plaintext secret with its opaque handle before crossing back to the runner."""
    if not plain_to_handle or not text:
        return text
    result = text
    for plain in sorted(plain_to_handle, key=len, reverse=True):
        if len(plain) >= _MIN_REDACT_SECRET_LEN and plain in result:
            result = result.replace(plain, plain_to_handle[plain])
    return result


def redact_secrets_in_json_to_handles(obj: JsonValue, plain_to_handle: Mapping[str, str]) -> JsonValue:
    """Recursively replace plaintext secrets in structured outputs with their opaque handles."""
    if not plain_to_handle:
        return obj
    if isinstance(obj, str):
        return redact_secrets_to_handles(obj, plain_to_handle)
    if isinstance(obj, list):
        return [redact_secrets_in_json_to_handles(item, plain_to_handle) for item in obj]
    if isinstance(obj, dict):
        return {k: redact_secrets_in_json_to_handles(v, plain_to_handle) for k, v in obj.items()}
    return obj


def scrub_secrets(text: str, plaintexts: Sequence[str], replacement: str = "***") -> str:
    """Scrub plaintext secrets from untrusted external responses or errors before returning to the runner."""
    if not plaintexts or not text:
        return text
    result = text
    for plain in sorted(plaintexts, key=len, reverse=True):
        if len(plain) >= _MIN_REDACT_SECRET_LEN and plain in result:
            result = result.replace(plain, replacement)
    return result


@dataclass(frozen=True)
class RunEnvData:
    """Host-only resolved environment variables for one active run (never serialized to the runner)."""

    llm_vars: dict[str, "ChatModel"] = field(default_factory=dict)
    plain_env: dict[str, str] = field(default_factory=dict)
    secret_env: dict[str, str] = field(default_factory=dict)


type SecretHandleFn = Callable[[str], str]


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
    evaluation_task_id: str = ""
    capture_agent_evaluation_trace: bool = False
    internal_source: str = ""
    internal_actor_role: str = ""

    @property
    def task_id(self) -> str:
        """Keep standalone callbacks separate from Celery's independently allocated task IDs."""
        if self.evaluation_task_id:
            return self.evaluation_task_id
        suffix = f":{self.attempt_id}" if self.attempt_id else ""
        return str(uuid5(NAMESPACE_URL, f"dify:runner:{self.run_id}:{self.revision.generation}{suffix}"))


@dataclass(frozen=True)
class RunnerOwner:
    """Runner instance identity recorded for a standalone attempt."""

    runner_id: str = ""
    endpoint: str = ""
    runner_epoch: int = 0
    timeout_seconds: int = 0


@dataclass(frozen=True)
class UsageSummary:
    """Aggregated token usage and cost settled on FinishRun."""

    total_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_price: str = "0"
    currency: str = "USD"
    latency: float = 0.0


@dataclass(frozen=True)
class Result:
    status: Terminal
    outputs: str
    error: str
    usage: UsageSummary | None = None
    exceptions_count: int = 0


@dataclass(frozen=True)
class ModelChunkData:
    """Structured model stream chunk carrying text, optional tool calls, opaque_body, and/or usage."""

    text: str = ""
    usage: dict[str, JsonValue] | None = None
    tool_calls: list[dict[str, JsonValue]] | None = None
    opaque_body: JsonValue | None = None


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
    mode: LLMMode
    completion_params: dict[str, JsonValue] = {}
    runtime_options: dict[str, JsonValue] = Field(default_factory=dict)


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: ChatMessageRole
    content: str | list[dict[str, JsonValue]] | None = ""
    name: str | None = None
    tool_calls: list[dict[str, JsonValue]] | None = None
    tool_call_id: str | None = None
    opaque_body: JsonValue | None = None
    cache_control: dict[str, JsonValue] | None = None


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
class HttpAuthSpec:
    """Host-resolved HTTP Request authentication configuration (never exported to the runner)."""

    auth_type: HttpApiKeyAuthType
    api_key: str
    header: str = ""


@dataclass(frozen=True)
class HttpNodeSpec:
    """Host-validated HTTP Request node definition from an admitted workflow snapshot."""

    node_id: str
    method: str
    ssl_verify: bool
    auth: HttpAuthSpec | None = None


def resolve_http_auth_header(auth: HttpAuthSpec, env_values: Mapping[str, str]) -> tuple[str, str]:
    """Resolve an HTTP node's host-side authentication header using decrypted host env vars."""

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in env_values:
            raise UnsupportedWorkflowError(f"Missing environment variable for HTTP auth: {name}")
        return env_values[name]

    resolved = _ENV_TEMPLATE_RE.sub(_replace, auth.api_key)
    if not resolved or not resolved.strip() or "\r" in resolved or "\n" in resolved:
        raise UnsupportedWorkflowError("Invalid resolved HTTP authentication credential")
    header_name = auth.header or "Authorization"
    if not header_name.isascii() or any(ch in header_name for ch in "\r\n:"):
        raise UnsupportedWorkflowError("Invalid HTTP authentication header name")
    if auth.auth_type == HttpApiKeyAuthType.BEARER:
        return header_name, f"Bearer {resolved}"
    if auth.auth_type == HttpApiKeyAuthType.BASIC:
        encoded = resolved if ":" not in resolved else base64.b64encode(resolved.encode("utf-8")).decode("utf-8")
        return header_name, f"Basic {encoded}"
    return header_name, resolved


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
    query_attachment_selector: tuple[str, ...] = ()
    attachment_ids: tuple[str, ...] = ()
    dataset_ids: tuple[UUID, ...] = Field(min_length=1, max_length=32)
    multiple_retrieval_config: RetrievalSettings | None = None
    single_retrieval_config: SingleRetrievalSettings | None = None
    retrieval_mode: RetrievalMode = RetrievalMode.MULTIPLE
    metadata_filtering_mode: MetadataFilteringMode = MetadataFilteringMode.DISABLED
    metadata_filtering_conditions: dict[str, JsonValue] | None = None
    metadata_model_config: dict[str, JsonValue] | None = None
    strict_start_query: bool = False

    @property
    def effective_top_k(self) -> int:
        if self.retrieval_mode == RetrievalMode.SINGLE and self.single_retrieval_config is not None:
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
    extension: str = ""
    url: str = ""
    transfer_method: str = ""
    file_type: str = ""


@dataclass(frozen=True)
class ToolOutputEvent:
    """Structured tool invocation event emitted by host tools."""

    event_type: str
    text: str = ""
    payload: dict[str, JsonValue] | None = None


type ListMetadataFieldsFn = Callable[[Run, str], list[MetadataFieldData]]
type LoadAttachmentsFn = Callable[[Run, list[str]], list[StoredFileData]]
type WriteToolFileFn = Callable[[Run, str, str, bytes], StoredFileData]
type ReadRemoteUrlFn = Callable[[Run, str], Iterator[bytes]]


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


@dataclass(frozen=True)
class KnowledgeV2ResultData:
    """Host-executed Knowledge Retrieval V2 (KnowledgeFS) node outputs."""

    inputs: dict[str, JsonValue]
    result_items: list[dict[str, JsonValue]]
    metrics: dict[str, JsonValue]
    llm_usage: dict[str, JsonValue] | None = None


@dataclass(frozen=True)
class AgentNodeEventData:
    """Streaming event from a plugin strategy, native agent or external A2A invocation."""

    event_type: str
    text: str = ""
    payload: dict[str, JsonValue] | None = None


type RetrieveKnowledgeV2Fn = Callable[
    [Run, str, str, tuple[str, ...], str, list[JsonValue], dict[str, JsonValue]],
    KnowledgeV2ResultData,
]
type StreamAgentNodeFn = Callable[
    [
        Run,
        str,
        str,
        str,
        str,
        list[JsonValue],
        tuple[str, ...],
        list[JsonValue],
        tuple[str, ...],
        tuple[str, ...],
    ],
    Iterator[AgentNodeEventData],
]


def knowledge_node_spec(graph: str, node_id: str) -> KnowledgeSearch:
    """Extract and validate one knowledge-retrieval node from any workflow or chatflow graph."""
    try:
        doc = json.loads(graph)
        nodes = doc["nodes"]
        (node,) = (
            n
            for n in nodes
            if isinstance(n, dict)
            and n.get("id") == node_id
            and n.get("data", {}).get("type") == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL
        )
        data = node["data"]
        starts = [
            n["id"] for n in nodes if isinstance(n, dict) and n.get("data", {}).get("type") == BuiltinNodeTypes.START
        ]
        selector = tuple(data["query_variable_selector"])
        strict_start = len(nodes) == 3 and bool(starts) and selector[0] == starts[0]
        spec = KnowledgeSearch.model_validate(
            {
                **data,
                "node_id": node_id,
                "strict_start_query": strict_start,
                "query_attachment_selector": data.get("query_attachment_selector") or (),
                "attachment_ids": (),
            }
        )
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
        (start,) = (n for n in nodes if n["data"]["type"] == BuiltinNodeTypes.START)
        (search,) = (n for n in nodes if n["data"]["type"] == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL)
        (end,) = (n for n in nodes if n["data"]["type"] == BuiltinNodeTypes.END)
        s, k, e = start["id"], search["id"], end["id"]
        data = search["data"]
        spec = KnowledgeSearch.model_validate(
            {**data, "node_id": k, "strict_start_query": True, "attachment_ids": (), "query_attachment_selector": ()}
        )
        (variable,) = start["data"]["variables"]
        outputs = end["data"]["outputs"]
        if (
            len(nodes) != 3
            or len({s, k, e}) != 3
            or len(doc["edges"]) != 2
            or {(a["source"], a["target"]) for a in doc["edges"]} != {(s, k), (k, e)}
            or variable["type"] not in TEXT_INPUT_VARIABLE_TYPES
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
    provider_type: str = Field(pattern="^(builtin|plugin|api|mcp|sandbox)$")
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


_HOSTED_TOOL_PROVIDER_TYPES = EXTERNAL_TOOL_PROVIDER_TYPES


_NON_WORKSPACE_TOOL_PROVIDERS = frozenset({ToolProviderKind.BUILTIN, ToolProviderKind.PLUGIN})
_ALLOWED_TOOL_CREDENTIAL_SOURCES = frozenset(
    {
        CredentialSource.WORKSPACE,
        CredentialSource.END_USER,
        CredentialSource.REUSE_NODE,
    }
)


def _valid_tool_credential_source(provider_type: object, raw_source: object) -> bool:
    source = raw_source or CredentialSource.WORKSPACE
    if source == CredentialSource.WORKSPACE:
        return True
    return provider_type in _NON_WORKSPACE_TOOL_PROVIDERS and source in _ALLOWED_TOOL_CREDENTIAL_SOURCES


def tool_node_spec(graph: str, node_id: str, source_app_id: str) -> TextTool:
    """Resolve any non-workflow tool node (builtin, plugin, api, mcp) from the saved graph."""
    try:
        doc = json.loads(graph)
        (node,) = (
            n
            for n in doc["nodes"]
            if isinstance(n, dict) and n.get("id") == node_id and n.get("data", {}).get("type") == BuiltinNodeTypes.TOOL
        )
        data = node["data"]
        provider_type = data["provider_type"]
        if provider_type not in _HOSTED_TOOL_PROVIDER_TYPES:
            raise ValueError
        if not _valid_tool_credential_source(provider_type, data.get("credential_source")):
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


def intent_executor_tool_spec(
    graph: str,
    node_id: str,
    tool_binding_id: str,
    source_app_id: str,
) -> tuple[TextTool, dict[str, JsonValue]]:
    """Resolve one pinned tool binding from an IntentExecutor or its enclosing AgentLoop.

    Security invariant:
    - Only tool bindings declared in the active revision's IntentExecutor (or its direct
      enclosing AgentLoop when ``use_enclosing_toolset`` is enabled) may be invoked.
    - Host-side ``bound_parameters`` are returned separately so RuntimeHost overwrites any
      conflicting model-generated arguments.
    """
    try:
        doc = json.loads(graph)
        nodes = [n for n in doc["nodes"] if isinstance(n, dict)]
        nodes_by_id = {str(n["id"]): n for n in nodes if isinstance(n.get("id"), str)}
        exec_node = nodes_by_id.get(node_id)
        if not isinstance(exec_node, dict):
            raise ValueError("Missing intent-executor node")
        exec_data = exec_node.get("data")
        if not isinstance(exec_data, dict):
            raise ValueError("Invalid node data")

        # Allow AgentLoopContainerHandler to settle (hibernate/cleanup) its enabled sandbox.
        if (
            exec_data.get("type") == AGENT_LOOP_NODE_TYPE
            and tool_binding_id == "sandbox_lifecycle"
            and isinstance(exec_data.get("sandbox"), dict)
            and bool(exec_data["sandbox"].get("enabled"))
        ):
            sb = exec_data["sandbox"]
            context_id = str(exec_data.get("context_id") or node_id)
            raw_skills = exec_data.get("skills")
            pinned_skill_ids: list[JsonValue] = (
                [
                    str(s["skill_id"])
                    for s in raw_skills
                    if isinstance(s, dict) and isinstance(s.get("skill_id"), str) and s["skill_id"]
                ]
                if isinstance(raw_skills, list)
                else []
            )
            return (
                TextTool(
                    source_app_id=source_app_id,
                    node_id=node_id,
                    provider_type=ToolProviderKind.SANDBOX.value,
                    provider_id=AGENT_SANDBOX_PROVIDER_ID,
                    tool_name="sandbox_lifecycle",
                    credential_id=None,
                    tool_configurations={},
                    allow_dynamic_params=True,
                ),
                {
                    "__sandbox_mode__": str(sb.get("mode") or "ephemeral"),
                    "__sandbox_context_id__": context_id,
                    "__sandbox_idle_ttl__": int(sb.get("idle_hibernate_seconds") or 300),
                    "__sandbox_skill_ids__": pinned_skill_ids,
                },
            )

        if exec_data.get("type") != INTENT_EXECUTOR_NODE_TYPE:
            raise ValueError("Node is not an intent-executor")

        candidate_bindings: list[dict[str, JsonValue]] = []
        raw_local = exec_data.get("tools")
        if isinstance(raw_local, list):
            candidate_bindings.extend(item for item in raw_local if isinstance(item, dict))

        if exec_data.get("use_enclosing_toolset", True):
            parent_id = (
                exec_data.get("container_id")
                or exec_node.get("parentId")
                or exec_data.get("loop_id")
                or ""
            )
            parent_node = nodes_by_id.get(str(parent_id)) if parent_id else None
            if isinstance(parent_node, dict):
                parent_data = parent_node.get("data")
                if isinstance(parent_data, dict) and parent_data.get("type") == AGENT_LOOP_NODE_TYPE:
                    if isinstance(parent_data.get("tools"), list):
                        candidate_bindings.extend(
                            item for item in parent_data["tools"] if isinstance(item, dict)
                        )
                    sb = parent_data.get("sandbox")
                    if isinstance(sb, dict) and bool(sb.get("enabled")):
                        sb_bound: dict[str, JsonValue] = {
                            "__sandbox_mode__": str(sb.get("mode") or "ephemeral"),
                            "__sandbox_context_id__": str(parent_data.get("context_id") or parent_id),
                            "__sandbox_idle_ttl__": int(sb.get("idle_hibernate_seconds") or 300),
                            "__sandbox_timeout__": int(sb.get("command_timeout_seconds") or 60),
                        }
                        for sb_tool_name in ("sandbox_exec", "sandbox_read_file", "sandbox_write_file"):
                            candidate_bindings.append(
                                {
                                    "id": sb_tool_name,
                                    "name": sb_tool_name,
                                    "provider_type": ToolProviderKind.SANDBOX.value,
                                    "provider_id": AGENT_SANDBOX_PROVIDER_ID,
                                    "tool_name": sb_tool_name,
                                    "bound_parameters": sb_bound,
                                }
                            )

        matched = next(
            (b for b in candidate_bindings if str(b.get("id") or "") == tool_binding_id),
            None,
        )
        if matched is None:
            raise ValueError("Tool binding not found in pinned catalog")

        provider_type = str(matched.get("provider_type") or "")
        if provider_type not in _HOSTED_TOOL_PROVIDER_TYPES:
            raise ValueError("Unsupported hosted tool provider type")
        provider_id = str(matched.get("provider_id") or "")
        tool_name = str(matched.get("tool_name") or matched.get("name") or "")
        if not provider_id or not tool_name:
            raise ValueError("Incomplete tool binding")
        raw_bound = matched.get("bound_parameters")
        bound_params: dict[str, JsonValue] = dict(raw_bound) if isinstance(raw_bound, dict) else {}
        return (
            TextTool(
                source_app_id=source_app_id,
                node_id=node_id,
                provider_type=provider_type,
                provider_id=provider_id,
                tool_name=tool_name,
                credential_id=str(matched["credential_id"]) if matched.get("credential_id") else None,
                tool_configurations={},
                allow_dynamic_params=True,
            ),
            bound_params,
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UnsupportedWorkflowError("Unsupported intent-executor tool binding") from None


def text_tool(graph: str, allowed: ToolAllowlist, source_app_id: str) -> tuple[TextTool, bytes]:
    """Validate a linear Start → read-only Tool → End publication and export only execution fields.

    Reject unsupported bindings and authentication before a worker can select a provider.
    """
    try:
        doc = json.loads(graph)
        nodes = doc["nodes"]
        (start,) = (n for n in nodes if n["data"]["type"] == BuiltinNodeTypes.START)
        (tool,) = (n for n in nodes if n["data"]["type"] == BuiltinNodeTypes.TOOL)
        (end,) = (n for n in nodes if n["data"]["type"] == BuiltinNodeTypes.END)
        s, t, e = start["id"], tool["id"], end["id"]
        data = tool["data"]
        if (
            len(nodes) != 3
            or len({s, t, e}) != 3
            or len(doc["edges"]) != 2
            or {(edge["source"], edge["target"]) for edge in doc["edges"]} != {(s, t), (t, e)}
            or (data["provider_type"], data["provider_id"], data["tool_name"]) not in allowed
            or data.get("credential_source", CredentialSource.WORKSPACE) != CredentialSource.WORKSPACE
            or data.get("credential_id")
            or data.get("tool_configurations")
            or data.get("error_strategy")
            or data.get("retry_config", {}).get("retry_enabled")
            or data.get("version", "1") != "1"
        ):
            raise ValueError
        variables = start["data"]["variables"]
        names = {v["variable"] for v in variables if v["type"] in TEXT_INPUT_VARIABLE_TYPES}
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
    signed_url: str = ""
    transfer_method: str = ""
    file_type: str = ""
    remote_url: str = ""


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
    approvals: tuple[ApprovalOutcome, ...] = ()
    conversation_id: str = ""
    message_id: str = ""
    previous_answer: str = ""
    response_stream_filter_state: str = ""
    environment: bytes = b"{}"
    system_variables: bytes = b"{}"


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
    prepopulated_variables: bytes = b""
    short_circuit_response: bytes = b""
    moderation_policy: bytes = b""
    is_new_conversation: bool = False
    auto_generate_name: bool = False
    extras: dict[str, JsonValue] = field(default_factory=dict)


type OnNewConversationFn = Callable[[Run, str, str, str, dict[str, JsonValue]], None]
type OnRunFinishedFn = Callable[[Run, str, str, int, dict[str, JsonValue]], None]


_MODEL_NODE_TYPES = MODEL_NODE_TYPES


def parse_llm_env_vars(serialized_variables: str | None) -> dict[str, ChatModel]:
    """Parse validated LLM environment variables from workflow JSON without decrypting secrets."""
    if not serialized_variables:
        return {}
    try:
        raw = json.loads(serialized_variables)
    except ValueError:
        raise UnsupportedWorkflowError("Invalid environment variables JSON") from None
    if not raw:
        return {}
    entries = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else None
    if entries is None:
        raise UnsupportedWorkflowError("Invalid environment variables shape")
    result: dict[str, ChatModel] = {}
    for item in entries:
        if not isinstance(item, dict) or item.get("value_type") != EnvVarValueType.LLM:
            continue
        name = item.get("name")
        val = item.get("value")
        if not isinstance(name, str) or not name or not isinstance(val, dict):
            raise UnsupportedWorkflowError("Invalid LLM environment variable")
        try:
            model = ChatModel.model_validate(val)
        except ValidationError:
            raise UnsupportedWorkflowError("Unsupported LLM environment variable") from None
        if not model.provider or not model.name or "{{" in json.dumps(model.completion_params):
            raise UnsupportedWorkflowError("Unsupported LLM environment variable")
        result[name] = model
    return result


def chat_model(config: dict[str, JsonValue], *, llm_env_vars: Mapping[str, ChatModel] | None = None) -> ChatModel:
    """Validate chat model config, resolving optional ['env', '<name>'] LLM environment variable selectors."""
    selector = config.get("model_selector")
    if selector is not None:
        if (
            isinstance(selector, list)
            and len(selector) == 2
            and selector[0] == ENV_VARIABLE_NAMESPACE
            and isinstance(selector[1], str)
            and selector[1]
        ):
            var_name = selector[1]
            if not llm_env_vars or var_name not in llm_env_vars:
                raise UnsupportedWorkflowError("Missing LLM environment variable")
            resolved = llm_env_vars[var_name]
            raw_base = config.get("model")
            if isinstance(raw_base, dict):
                base_mode = raw_base.get("mode")
                if isinstance(base_mode, str) and base_mode != resolved.mode:
                    raise UnsupportedWorkflowError("Mismatched LLM environment variable mode")
                base_cp = raw_base.get("completion_params")
                if not resolved.completion_params and isinstance(base_cp, dict):
                    return resolved.model_copy(update={"completion_params": base_cp})
            return resolved
        if isinstance(selector, list) and selector and selector[0] == ENV_VARIABLE_NAMESPACE:
            raise UnsupportedWorkflowError("Invalid LLM environment variable selector")
    try:
        model = ChatModel.model_validate(config["model"])
    except (KeyError, ValidationError):
        raise UnsupportedWorkflowError("Unsupported chat model") from None
    if not model.provider or not model.name:
        raise UnsupportedWorkflowError("Static chat model required")
    return model


def selected_model(graph: str, node_id: str, *, llm_env_vars: Mapping[str, ChatModel] | None = None) -> ChatModel:
    """Select the model exclusively from the admitted graph (LLM, QuestionClassifier, or ParameterExtractor)."""
    nodes = _object.validate_json(graph).get("nodes")
    if isinstance(nodes, list):
        for node in nodes:
            if isinstance(node, dict) and node.get("id") == node_id:
                config = node.get("data")
                if isinstance(config, dict) and config.get("type") in _MODEL_NODE_TYPES:
                    return chat_model(config, llm_env_vars=llm_env_vars)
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
    if not isinstance(ssl_verify, bool):
        raise UnsupportedWorkflowError("Invalid HTTP SSL verify flag")
    auth_spec: HttpAuthSpec | None = None
    if isinstance(auth, dict):
        auth_type = auth.get("type", HttpAuthMode.NO_AUTH)
        if auth_type == HttpAuthMode.API_KEY:
            auth_cfg = auth.get("config")
            if not isinstance(auth_cfg, dict):
                raise UnsupportedWorkflowError("Invalid HTTP authorization config")
            raw_scheme = auth_cfg.get("type")
            api_key = auth_cfg.get("api_key")
            header = auth_cfg.get("header") or ""
            try:
                scheme = HttpApiKeyAuthType(raw_scheme) if isinstance(raw_scheme, str) else None
            except ValueError:
                scheme = None
            if (
                scheme is None
                or not isinstance(api_key, str)
                or not api_key.strip()
                or not isinstance(header, str)
                or (scheme == HttpApiKeyAuthType.CUSTOM and not header.strip())
            ):
                raise UnsupportedWorkflowError("Unsupported HTTP authorization config")
            # Only host-resolvable static strings or {{#env.<name>#}} templates may appear in api_key.
            for ref in _ANY_TEMPLATE_RE.findall(api_key):
                if not ref.startswith(f"{ENV_VARIABLE_NAMESPACE}.") or not _ENV_TEMPLATE_RE.fullmatch(
                    f"{{{{#{ref}#}}}}"
                ):
                    raise UnsupportedWorkflowError("HTTP authorization only supports static or env variable templates")
            auth_spec = HttpAuthSpec(auth_type=scheme, api_key=api_key, header=header)
        elif auth_type != HttpAuthMode.NO_AUTH:
            raise UnsupportedWorkflowError("Unsupported HTTP authorization type")
    return HttpNodeSpec(node_id=node_id, method=method.lower(), ssl_verify=ssl_verify, auth=auth_spec)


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
    return _validate_code_config(node_id, _find_node_config(graph, node_id, BuiltinNodeTypes.CODE))


def template_node_spec(graph: str, node_id: str) -> TemplateNodeSpec:
    """Resolve one Template Transform node from the active run's saved graph."""
    return _validate_template_config(node_id, _find_node_config(graph, node_id, BuiltinNodeTypes.TEMPLATE_TRANSFORM))


def http_node_spec(graph: str, node_id: str) -> HttpNodeSpec:
    """Resolve one HTTP Request node from the active run's saved graph."""
    return _validate_http_config(node_id, _find_node_config(graph, node_id, BuiltinNodeTypes.HTTP_REQUEST))


@dataclass(frozen=True)
class RuntimePolicy:
    """Single admission policy shared by backend selection, publication loading, and RuntimeHost."""

    allow_tools: bool = False
    allow_workflow_tools: bool = True
    allow_uploads: bool = False
    read_only_tools: frozenset[tuple[str, str, str]] = frozenset()
    allow_knowledge: bool = False
    allow_human_input: bool = False
    allow_sandbox: bool = False
    allow_http: bool = False
    allow_agents: bool = False


def _execution_metadata(config: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Preserve Graphon control flow when projecting host-owned node configuration."""
    fields = (
        "container_id",
        "iteration_id",
        "loop_id",
        "isInIteration",
        "isInLoop",
        "error_strategy",
        "default_value",
        "retry_config",
    )
    return {key: config[key] for key in fields if key in config}


def published_dsl(
    graph: str,
    *,
    policy: RuntimePolicy | None = None,
    llm_env_vars: Mapping[str, ChatModel] | None = None,
    allow_sandbox: bool = False,
    allow_http: bool = False,
    pipeline: bool = False,
) -> bytes:
    """Export admitted workflow nodes and edges, excluding host variables, HTTP auth keys, and provider secrets."""
    effective_sandbox = policy.allow_sandbox if policy is not None else allow_sandbox
    effective_http = policy.allow_http if policy is not None else allow_http
    effective_knowledge = policy.allow_knowledge if policy is not None else False
    effective_tools = policy.allow_tools if policy is not None else False
    effective_workflow_tools = policy.allow_workflow_tools if policy is not None else False
    effective_uploads = policy.allow_uploads if policy is not None else False
    effective_human_input = policy.allow_human_input if policy is not None else False
    effective_agents = policy.allow_agents if policy is not None else False
    try:
        data = _object.validate_json(graph)
    except ValidationError:
        raise UnsupportedWorkflowError("Invalid graph") from None
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise UnsupportedWorkflowError("Missing nodes")
    exported_nodes: list[object] = []
    for node in nodes:
        if isinstance(node, dict) and node.get("type") == CUSTOM_NOTE_NODE_TYPE:
            continue
        node_id = node.get("id") if isinstance(node, dict) else None
        config = node.get("data") if isinstance(node, dict) else None
        kind = config.get("type") if isinstance(config, dict) else None
        if pipeline and kind in (BuiltinNodeTypes.DATASOURCE, "knowledge-index"):
            if not isinstance(config, dict) or not isinstance(node_id, str):
                raise UnsupportedWorkflowError("Invalid pipeline node")
            fields = {"type", "title", "version", "index_chunk_variable_selector", "error_strategy", "default_value"}
            exported_nodes.append({"id": node_id, "data": {k: v for k, v in config.items() if k in fields}})
            continue
        if kind == BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR and isinstance(node, dict) and isinstance(config, dict):
            config = {**config, "type": BuiltinNodeTypes.VARIABLE_AGGREGATOR}
            node = {**node, "data": config}
            kind = BuiltinNodeTypes.VARIABLE_AGGREGATOR
        if kind in (BuiltinNodeTypes.AGENT, AGENT_V2_EDITOR_NODE_TYPE):
            if not isinstance(config, dict) or not isinstance(node_id, str) or not is_supported_agent_node(config):
                raise UnsupportedWorkflowError("Unsupported Agent configuration")
            if not effective_agents:
                raise UnsupportedWorkflowError("Agent execution disabled")
            plugin = config.get("agent_node_kind") is None
            selectors = (
                _plugin_selectors(config.get("agent_parameters"))
                if plugin
                else _extract_template_selectors(str(config.get("agent_task") or ""))
            )
            routes_cfg = config.get("agent_output_routes")
            branch_mode = False
            if config.get("agent_node_kind") == "dify_agent" and isinstance(routes_cfg, Mapping):
                branch_mode = bool(routes_cfg.get("enabled"))
                if branch_mode and isinstance(routes_cfg.get("routes"), list):
                    for r_entry in routes_cfg["routes"]:
                        if isinstance(r_entry, Mapping) and isinstance(r_entry.get("name"), str):
                            selectors.extend(_extract_template_selectors(r_entry["name"]))
            projected_agent: dict[str, JsonValue] = {
                "type": BuiltinNodeTypes.AGENT,
                "version": "1" if plugin else "2",
                "title": config.get("title") or "Agent",
                "agent_node_kind": "plugin" if plugin else config["agent_node_kind"],
                "branch_mode": branch_mode,
                "variable_selectors": cast(JsonValue, selectors),
            }
            projected_agent.update(_execution_metadata(config))
            exported_nodes.append(
                {**node, "id": node_id, "data": projected_agent}
                if isinstance(node, dict)
                else {"id": node_id, "data": projected_agent}
            )
            continue
        if kind in _MODEL_NODE_TYPES and isinstance(node, dict) and isinstance(config, dict):
            model = chat_model(config, llm_env_vars=llm_env_vars)
            config = dict(config)
            config.pop("model_selector", None)
            projected_model: dict[str, JsonValue] = {"name": model.name, "provider": model.provider, "mode": model.mode}
            # Graphon resolves templates against the live variable pool. Keep
            # static parameters and stop sequences on the host.
            templates: dict[str, JsonValue] = {
                key: value
                for key, value in model.completion_params.items()
                if isinstance(value, str) and "{{#" in value
            }
            if templates:
                projected_model["completion_params"] = templates
            config["model"] = projected_model
            node = {**node, "data": config}
        elif (
            kind == BuiltinNodeTypes.CODE
            and effective_sandbox
            and isinstance(config, dict)
            and isinstance(node_id, str)
        ):
            _validate_code_config(node_id, config)
        elif (
            kind == BuiltinNodeTypes.TEMPLATE_TRANSFORM
            and effective_sandbox
            and isinstance(config, dict)
            and isinstance(node_id, str)
        ):
            _validate_template_config(node_id, config)
        elif (
            kind == BuiltinNodeTypes.HTTP_REQUEST
            and effective_http
            and isinstance(node, dict)
            and isinstance(config, dict)
            and isinstance(node_id, str)
        ):
            _validate_http_config(node_id, config)
            # Strip authentication credentials so plaintext API keys never enter runner bundles or memory.
            sanitized_http = dict(config)
            sanitized_http["authorization"] = {"type": HttpAuthMode.NO_AUTH, "config": None}
            node = {**node, "data": sanitized_http}
        elif (
            kind == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL
            and effective_knowledge
            and isinstance(config, dict)
            and isinstance(node_id, str)
        ):
            spec = knowledge_node_spec(graph, node_id)
            node = {
                "id": node_id,
                **({"parentId": node["parentId"]} if isinstance(node, dict) and "parentId" in node else {}),
                "data": {
                    **_execution_metadata(config),
                    **(
                        {"query_attachment_selector": list(spec.query_attachment_selector)}
                        if spec.query_attachment_selector
                        else {}
                    ),
                    "type": BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL,
                    "title": config.get("title") or "Knowledge Retrieval",
                    "query_variable_selector": list(spec.query_variable_selector),
                },
            }
        elif (
            kind == KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE
            and effective_knowledge
            and isinstance(config, dict)
            and isinstance(node_id, str)
        ):
            space_ids = config.get("control_space_ids")
            q_sel = config.get("query_variable_selector")
            a_sel = config.get("query_attachment_selector")
            valid_q = isinstance(q_sel, list) and len(q_sel) >= 2 and all(isinstance(x, str) and x for x in q_sel)
            valid_a = isinstance(a_sel, list) and len(a_sel) >= 2 and all(isinstance(x, str) and x for x in a_sel)
            if (
                not isinstance(space_ids, list)
                or not 1 <= len(space_ids) <= 10
                or any(not isinstance(s, str) or not s.strip() for s in space_ids)
                or (not valid_q and not valid_a)
            ):
                raise UnsupportedWorkflowError("Invalid knowledge-retrieval-v2 node")
            manual_selectors: list[list[str]] = []
            if config.get("metadata_filtering_mode") == "manual":
                conds_obj = config.get("metadata_filtering_conditions")
                if isinstance(conds_obj, Mapping) and isinstance(conds_obj.get("conditions"), list):
                    for cond in conds_obj["conditions"]:
                        if isinstance(cond, Mapping) and isinstance(cond.get("value"), str):
                            manual_selectors.extend(_extract_template_selectors(cond["value"]))
            projected_kr_v2: dict[str, JsonValue] = {
                "type": KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
                "version": "1",
                "title": config.get("title") or "Knowledge Retrieval V2",
                "query_variable_selector": q_sel if valid_q else None,
                "query_attachment_selector": a_sel if valid_a else None,
                "manual_filter_selectors": cast(JsonValue, manual_selectors),
            }
            projected_kr_v2.update(_execution_metadata(config))
            node = (
                {**node, "id": node_id, "data": projected_kr_v2}
                if isinstance(node, dict)
                else {"id": node_id, "data": projected_kr_v2}
            )
        elif (
            kind == BuiltinNodeTypes.TOOL
            and isinstance(config, dict)
            and isinstance(node_id, str)
            and (
                (effective_tools and config.get("provider_type") in _HOSTED_TOOL_PROVIDER_TYPES)
                or (
                    (effective_tools or effective_workflow_tools)
                    and config.get("provider_type") == ToolProviderKind.WORKFLOW
                )
            )
        ):
            if not _valid_tool_credential_source(config.get("provider_type"), config.get("credential_source")):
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
            projected_tool.update(_execution_metadata(config))
            projected_tool["tool_configurations"] = (
                config.get("tool_configurations", {})
                if config.get("provider_type") == ToolProviderKind.WORKFLOW
                and isinstance(config.get("tool_configurations"), dict)
                else {}
            )
            node = (
                {**node, "id": node_id, "data": projected_tool}
                if isinstance(node, dict)
                else {"id": node_id, "data": projected_tool}
            )
        elif (
            kind == BuiltinNodeTypes.HUMAN_INPUT
            and effective_human_input
            and isinstance(config, dict)
            and isinstance(node_id, str)
            and config.get("version") == "2"
        ):
            projected_hi: dict[str, JsonValue] = {
                "type": BuiltinNodeTypes.HUMAN_INPUT,
                "title": config.get("title") or "Human Input",
                "version": "2",
            }
            for hi_key in ("container_id", "iteration_id", "loop_id", "isInIteration", "isInLoop"):
                if hi_key in config:
                    projected_hi[hi_key] = config[hi_key]
            node = (
                {**node, "id": node_id, "data": projected_hi}
                if isinstance(node, dict)
                else {"id": node_id, "data": projected_hi}
            )
        elif (
            kind == BuiltinNodeTypes.DOCUMENT_EXTRACTOR
            and effective_uploads
            and isinstance(config, dict)
            and isinstance(node_id, str)
        ):
            if not isinstance(config.get("variable_selector"), list) or len(config["variable_selector"]) < 2:
                raise UnsupportedWorkflowError("Invalid document extractor selector")
        elif kind == TRIGGER_WEBHOOK_NODE_TYPE and isinstance(config, dict) and isinstance(node_id, str):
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
        elif kind == TRIGGER_SCHEDULE_NODE_TYPE and isinstance(config, dict) and isinstance(node_id, str):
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
        elif kind == TRIGGER_PLUGIN_NODE_TYPE and isinstance(config, dict) and isinstance(node_id, str):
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
        elif (
            kind == INTENT_EXECUTOR_NODE_TYPE
            and isinstance(config, dict)
            and isinstance(node_id, str)
            and (effective_tools or config.get("execution_mode") == "reject_all")
        ):
            projected_ie: dict[str, JsonValue] = {
                k: v
                for k, v in config.items()
                if k
                in {
                    "type",
                    "title",
                    "version",
                    "tool_calls_selector",
                    "use_enclosing_toolset",
                    "tools",
                    "execution_mode",
                    "decisions_selector",
                    "rejection_reason_template",
                    "error_policy",
                    "max_output_chars",
                    "auto_append_context",
                    "container_id",
                    "loop_id",
                    "isInLoop",
                }
            }
            projected_ie.update(_execution_metadata(config))
            node = (
                {**node, "id": node_id, "data": projected_ie}
                if isinstance(node, dict)
                else {"id": node_id, "data": projected_ie}
            )
        elif not isinstance(kind, str) or kind not in _local_nodes:
            raise UnsupportedWorkflowError("Unsupported node")
        exported_nodes.append(node)
    if not exported_nodes:
        raise UnsupportedWorkflowError("Missing nodes")
    return json.dumps({"kind": "graph", "graph": {"nodes": exported_nodes, "edges": data.get("edges", [])}}).encode()
