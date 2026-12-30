"""Host-backed adapters for Code, Template Transform, and HTTP Request nodes. No API imports."""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.http.response import HttpResponse
from graphon.nodes.code.entities import CodeLanguage
from graphon.template_rendering import Jinja2TemplateRenderer, TemplateRenderError

ExecuteCodeCallback = Callable[[rt.ExecuteCodeRequest], rt.ExecuteCodeResponse]
RenderTemplateCallback = Callable[[rt.RenderTemplateRequest], rt.RenderTemplateResponse]
HttpProxyCallback = Callable[[rt.HttpProxyReq], rt.HttpProxyResp]


class HostCodeExecutionError(RuntimeError):
    """Host sandbox execution error surfaced cleanly to Graphon CodeNode."""


class HostHttpRequestError(RuntimeError):
    """Host HTTP proxy error surfaced cleanly to Graphon HttpRequestNode."""


class HostHttpMaxRetriesError(HostHttpRequestError):
    """Retry exhaustion error for Graphon HttpClientProtocol."""


class HostCodeExecutor:
    """Delegate CodeNode execution to RuntimeHost ExecuteSandboxCode."""

    def __init__(self, node_id: str, execute_code: ExecuteCodeCallback) -> None:
        self._node_id = node_id
        self._execute_code = execute_code

    def execute(
        self,
        *,
        language: CodeLanguage,
        code: str,
        inputs: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        try:
            payload = json.dumps(
                dict(inputs), ensure_ascii=False, allow_nan=False
            ).encode()
            response = self._execute_code(
                rt.ExecuteCodeRequest(
                    node_id=self._node_id,
                    language=language.value,
                    code=code,
                    inputs_json=payload,
                )
            )
            result = json.loads(response.outputs_json or b"{}")
        except Exception as exc:
            raise HostCodeExecutionError(str(exc)) from exc
        if not isinstance(result, dict):
            raise HostCodeExecutionError("Code output must be a JSON object")
        return result

    def is_execution_error(self, error: Exception) -> bool:
        return isinstance(error, HostCodeExecutionError)


class HostTemplateRenderer(Jinja2TemplateRenderer):
    """Delegate TemplateTransformNode rendering to RuntimeHost RenderSandboxTemplate."""

    def __init__(self, node_id: str, render_template: RenderTemplateCallback) -> None:
        self._node_id = node_id
        self._render_template = render_template

    def render_template(self, template: str, variables: Mapping[str, Any]) -> str:
        try:
            payload = json.dumps(
                dict(variables), ensure_ascii=False, allow_nan=False
            ).encode()
            response = self._render_template(
                rt.RenderTemplateRequest(
                    node_id=self._node_id,
                    template=template,
                    inputs_json=payload,
                )
            )
            return response.output
        except Exception as exc:
            raise TemplateRenderError(str(exc)) from exc


def _encode_multipart_form_data(
    data: object = None,
    files: object = None,
) -> tuple[bytes, str]:
    """Encode text fields and binary file parts as RFC 7578 multipart/form-data."""
    boundary = f"dify-runner-{secrets.token_hex(16)}"
    parts: list[bytes] = []
    if data:
        items = list(data.items()) if isinstance(data, Mapping) else list(data)  # type: ignore[arg-type]
        for key, value in items:
            safe_name = str(key).replace('"', "%22").replace("\r", "").replace("\n", "")
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{safe_name}"\r\n\r\n'
                f"{value}\r\n".encode()
            )
    if files:
        file_items = list(files.items()) if isinstance(files, Mapping) else list(files)  # type: ignore[arg-type]
        for field_name, spec in file_items:
            safe_field = str(field_name).replace('"', "%22").replace("\r", "").replace("\n", "")
            filename = safe_field
            raw_bytes = b""
            mime = "application/octet-stream"
            if isinstance(spec, (tuple, list)):
                if len(spec) >= 1 and spec[0] is not None:
                    filename = str(spec[0]).replace('"', "%22").replace("\r", "").replace("\n", "")
                if len(spec) >= 2:
                    payload = spec[1]
                    if hasattr(payload, "read"):
                        payload = payload.read()
                    raw_bytes = (
                        bytes(payload)
                        if isinstance(payload, (bytes, bytearray))
                        else str(payload).encode("utf-8")
                    )
                if len(spec) >= 3 and spec[2]:
                    mime = str(spec[2]).replace("\r", "").replace("\n", "")
            elif isinstance(spec, (bytes, bytearray)):
                raw_bytes = bytes(spec)
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{safe_field}"; filename="{filename}"\r\n'
                f"Content-Type: {mime}\r\n\r\n".encode()
                + raw_bytes
                + b"\r\n"
            )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _merge_query_params(url: str, params: object) -> str:
    if not params:
        return url
    parts = urlsplit(url)
    existing = parse_qsl(parts.query, keep_blank_values=True)
    extra = list(params.items()) if isinstance(params, Mapping) else list(params)  # type: ignore[arg-type]
    query = urlencode([*existing, *((str(k), str(v)) for k, v in extra)], doseq=True)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


class HostHttpClient:
    """Delegate HttpRequestNode calls to RuntimeHost HttpProxyRequest."""

    def __init__(self, node_id: str, http_proxy: HttpProxyCallback) -> None:
        self._node_id = node_id
        self._http_proxy = http_proxy

    @property
    def max_retries_exceeded_error(self) -> type[Exception]:
        return HostHttpMaxRetriesError

    @property
    def request_error(self) -> type[Exception]:
        return HostHttpRequestError

    def _send(
        self, method: str, url: str, max_retries: int = 0, **kwargs: Any
    ) -> HttpResponse:
        target_url = _merge_query_params(url, kwargs.get("params"))
        raw_headers = dict(kwargs.get("headers") or {})
        lower_names = {str(k).lower() for k in raw_headers}
        body = b""
        if kwargs.get("files"):
            ct_key = next(
                (k for k in raw_headers if str(k).lower() == "content-type"), None
            )
            body, multipart_ct = _encode_multipart_form_data(
                data=kwargs.get("data"),
                files=kwargs.get("files"),
            )
            if ct_key is not None:
                del raw_headers[ct_key]
            raw_headers["Content-Type"] = multipart_ct
        elif kwargs.get("json") is not None:
            body = json.dumps(
                kwargs["json"], ensure_ascii=False, allow_nan=False
            ).encode()
            if "content-type" not in lower_names:
                raw_headers["Content-Type"] = "application/json"
        elif kwargs.get("content") is not None:
            content = kwargs["content"]
            body = (
                bytes(content)
                if isinstance(content, (bytes, bytearray))
                else str(content).encode("utf-8")
            )
        elif kwargs.get("data") is not None:
            data = kwargs["data"]
            if isinstance(data, (bytes, bytearray)):
                body = bytes(data)
            elif isinstance(data, str):
                body = data.encode("utf-8")
            else:
                ct_key = next(
                    (k for k in raw_headers if str(k).lower() == "content-type"), None
                )
                ct_val = str(raw_headers[ct_key]).lower() if ct_key is not None else ""
                if ct_val.startswith("multipart/form-data"):
                    body, multipart_ct = _encode_multipart_form_data(data)
                    if ct_key is not None:
                        del raw_headers[ct_key]
                    raw_headers["Content-Type"] = multipart_ct
                else:
                    body = urlencode(data, doseq=True).encode("utf-8")
                    if "content-type" not in lower_names:
                        raw_headers["Content-Type"] = (
                            "application/x-www-form-urlencoded"
                        )
        timeout = kwargs.get("timeout")
        connect = read = write = 0
        if isinstance(timeout, (tuple, list)) and len(timeout) >= 3:
            connect, read, write = (
                int(timeout[0] or 0),
                int(timeout[1] or 0),
                int(timeout[2] or 0),
            )
        elif isinstance(timeout, (int, float)) and timeout > 0:
            connect = read = write = int(timeout)
        request = rt.HttpProxyReq(
            node_id=self._node_id,
            method=method.lower(),
            url=target_url,
            headers=[
                rt.HttpHeader(name=str(k), value=str(v)) for k, v in raw_headers.items()
            ],
            body=body,
            connect_timeout_seconds=max(connect, 0),
            read_timeout_seconds=max(read, 0),
            write_timeout_seconds=max(write, 0),
            ssl_verify=bool(kwargs.get("ssl_verify", True)),
            max_retries=max(int(max_retries), 0),
        )
        try:
            response = self._http_proxy(request)
        except Exception as exc:
            raise HostHttpRequestError(str(exc)) from exc
        normalized_headers: dict[str, str] = {}
        for h in response.headers:
            lk = h.name.lower()
            if lk in normalized_headers:
                sep = "; " if lk == "set-cookie" else ", "
                normalized_headers[lk] = f"{normalized_headers[lk]}{sep}{h.value}"
            else:
                normalized_headers[lk] = h.value
        return HttpResponse(
            status_code=response.status_code,
            headers=normalized_headers,
            content=response.body,
            url=target_url,
        )

    def get(self, url: str, max_retries: int = 0, **kwargs: Any) -> HttpResponse:
        return self._send("get", url, max_retries=max_retries, **kwargs)

    def head(self, url: str, max_retries: int = 0, **kwargs: Any) -> HttpResponse:
        return self._send("head", url, max_retries=max_retries, **kwargs)

    def post(self, url: str, max_retries: int = 0, **kwargs: Any) -> HttpResponse:
        return self._send("post", url, max_retries=max_retries, **kwargs)

    def put(self, url: str, max_retries: int = 0, **kwargs: Any) -> HttpResponse:
        return self._send("put", url, max_retries=max_retries, **kwargs)

    def delete(self, url: str, max_retries: int = 0, **kwargs: Any) -> HttpResponse:
        return self._send("delete", url, max_retries=max_retries, **kwargs)

    def patch(self, url: str, max_retries: int = 0, **kwargs: Any) -> HttpResponse:
        return self._send("patch", url, max_retries=max_retries, **kwargs)
