from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.dsl.entities import DslCodeSettings
from graphon.enums import WorkflowNodeExecutionStatus as Status
from graphon.http import HttpResponse
from graphon.node_events.base import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.nodes.code.code_node import CodeNode as GraphonCodeNode
from graphon.nodes.code.entities import CodeLanguage, CodeNodeData
from graphon.nodes.code.limits import CodeNodeLimits
from graphon.nodes.http_request import HttpRequestNode, HttpRequestNodeData, build_http_request_config
from graphon.nodes.http_request.entities import Response
from graphon.nodes.http_request.executor import Executor
from graphon.nodes.template_transform import TemplateTransformNode
from graphon.nodes.template_transform.entities import TemplateTransformNodeData
from graphon.runtime.init_params import InitParams
from graphon.runtime.runtime_state import RuntimeState
from graphon.template_rendering import Jinja2TemplateRenderer
from graphon.variables.segments import ArrayFileSegment

from .host import HOST_EXECUTION_TIMEOUT_SECONDS, Host, NodeInputError


def _run_safely(run: Callable[[], NodeRunResult]) -> NodeRunResult:
    # Graphon can include inputs and exception text in failures. Neither is safe to forward.
    try:
        result = run()
        if result.status == Status.SUCCEEDED:
            return result
        message = "Compute output failed validation"
    except grpc.RpcError as exc:
        message = f"Host compute RPC failed: {exc.code().name}"
    except NodeInputError as exc:
        message = str(exc)
    except (ValueError, TypeError):
        message = "Invalid compute request or response"
    except Exception:  # noqa: BLE001 - Never expose arbitrary exception text to Graphon.
        message = "Compute node failed"
    return NodeRunResult(status=Status.FAILED, error=message)


@dataclass
class _Sandbox(Jinja2TemplateRenderer):
    host: Host

    def execute(self, *, language: CodeLanguage, code: str, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        response = self.host.client.compute.ExecuteSandboxCode(
            rt.ExecuteCodeRequest(
                language=language, code=code, inputs_json=json.dumps(inputs, allow_nan=False).encode()
            ),
            timeout=HOST_EXECUTION_TIMEOUT_SECONDS,
        )
        outputs = json.loads(response.outputs_json)
        if not isinstance(outputs, dict):
            raise NodeInputError("Expected a JSON object from the code sandbox")
        return outputs

    def is_execution_error(self, error: Exception) -> bool:
        # Propagate to _run_safely instead of stringifying the RPC exception.
        return False

    def render_template(self, template: str, variables: Mapping[str, Any]) -> str:
        return self.host.client.compute.RenderSandboxTemplate(
            rt.RenderTemplateRequest(template=template, inputs_json=json.dumps(variables, allow_nan=False).encode()),
            timeout=HOST_EXECUTION_TIMEOUT_SECONDS,
        ).output


# Import the built-ins first and inherit their versions: Graphon uses setdefault for external nodes.
class CodeNode(GraphonCodeNode):
    def __init__(
        self, node_id: str, data: CodeNodeData, *, init_params: InitParams, runtime_state: RuntimeState, host: Host
    ) -> None:
        settings = DslCodeSettings()
        super().__init__(
            node_id,
            data,
            init_params=init_params,
            runtime_state=runtime_state,
            code_executor=_Sandbox(host),
            code_limits=CodeNodeLimits(
                max_string_length=settings.max_string_length,
                max_number=settings.max_number,
                min_number=settings.min_number,
                max_precision=settings.max_precision,
                max_depth=settings.max_depth,
                max_number_array_length=settings.max_number_array_length,
                max_string_array_length=settings.max_string_array_length,
                max_object_array_length=settings.max_object_array_length,
            ),
        )

    def _run(self) -> NodeRunResult:
        return _run_safely(super()._run)


class TemplateNode(TemplateTransformNode):
    def __init__(
        self,
        node_id: str,
        data: TemplateTransformNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        host: Host,
    ) -> None:
        super().__init__(
            node_id, data, init_params=init_params, runtime_state=runtime_state, jinja2_template_renderer=_Sandbox(host)
        )

    def _run(self) -> NodeRunResult:
        return _run_safely(super()._run)


class _NoIO:
    """Use only Executor's request preparation, never its transports or file access."""

    request_error = max_retries_exceeded_error = RuntimeError

    def download(self, *args: Any, **kwargs: Any) -> bytes:
        raise NodeInputError("Direct file access is disabled")

    def get(self, *args: Any, **kwargs: Any) -> HttpResponse:
        raise NodeInputError("Direct HTTP access is disabled")

    head = post = put = delete = patch = get


class HttpNode(Node[HttpRequestNodeData]):
    node_type = HttpRequestNode.node_type

    @classmethod
    def version(cls) -> str:
        return HttpRequestNode.version()

    def __init__(
        self,
        node_id: str,
        data: HttpRequestNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        host: Host,
    ) -> None:
        super().__init__(node_id, data, init_params=init_params, runtime_state=runtime_state)
        self._host = host

    @property
    def retry(self) -> bool:
        return self.node_data.retry_config.retry_enabled

    def _run(self) -> NodeRunResult:
        return _run_safely(self._proxy)

    def _proxy(self) -> NodeRunResult:
        body = self.node_data.body
        if body and (body.type in {"binary", "form-data"} or any(item.type == "file" for item in body.data)):
            raise NodeInputError("Unsupported HTTP body type")
        config = build_http_request_config()
        request = Executor(
            # Executor expands authorization in place. Keep secrets out of the node definition.
            node_data=self.node_data.model_copy(deep=True),
            timeout=config.default_timeout(),
            variable_pool=self.runtime_state.variable_pool,
            http_request_config=config,
            http_client=_NoIO(),
            file_manager=_NoIO(),
        )
        url = urlsplit(request.url)
        query = "&".join(filter(None, (url.query, urlencode(request.params or []))))
        content = b""
        if body and body.type == "json":
            content = json.dumps(request.json, ensure_ascii=False, allow_nan=False).encode()
        elif request.data is not None:
            content = urlencode(request.data).encode()
        elif isinstance(request.content, str):
            content = request.content.encode()
        result = self._host.client.compute.HttpProxyRequest(
            rt.HttpProxyReq(
                method=request.method.upper(),
                url=url._replace(query=query, fragment="").geturl(),
                headers=[rt.HttpHeader(name=k, value=v) for k, v in request.build_headers().items()],
                body=content,
            ),
            timeout=HOST_EXECUTION_TIMEOUT_SECONDS,
        )
        response = HttpResponse(
            status_code=result.status_code,
            headers={h.name.lower(): h.value for h in result.headers},
            content=result.body,
        )
        if not 100 <= response.status_code <= 599:
            raise NodeInputError("Invalid HTTP status code")
        if not response.is_success and (self.error_strategy or self.retry):
            raise NodeInputError(f"HTTP request failed with status {response.status_code}")
        if len(result.body) > config.max_text_size:
            raise NodeInputError("HTTP response exceeds the text size limit")
        if Response(response).is_file:
            raise NodeInputError("HTTP file responses are unsupported")
        return NodeRunResult(
            status=Status.SUCCEEDED,
            outputs={
                "status_code": response.status_code,
                "headers": dict(response.headers),
                "body": response.text,
                "files": ArrayFileSegment(value=[]),
            },
        )
