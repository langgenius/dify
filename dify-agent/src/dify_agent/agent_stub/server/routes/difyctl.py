"""Embedded reverse-tunnel proxy routes for ``dify-agent difyctl`` calls.

Mounted exclusively on ``embedded_agent_stub_app`` (never on the external HTTP
server). Each request arrives over an authenticated reversed HTTP/2-over-WS
tunnel whose ASGI scope carries a trusted ``AgentStubPrincipal`` holding the
run-scoped ``difyctl_token`` in server memory.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from urllib.parse import unquote

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from dify_agent.agent_stub.server.routes.agent_stub import AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY
from dify_agent.agent_stub.server.tokens.agent_stub import AgentStubPrincipal

_PUBLIC_METADATA_PATHS = frozenset({"_catalog", "_version"})
_FORWARDED_REQUEST_HEADERS: tuple[str, ...] = (
    "Content-Type",
    "Accept",
    "X-Dify-Catalog",
    "X-Dify-Stream-Result",
    "X-Dify-Job-Wait-Seconds",
    "X-Dify-File-Result",
    "Idempotency-Key",
)
# Disable read timeout (read=None) so long-lived SSE streams from Dify OpenAPI are not cut off.
_UPSTREAM_TIMEOUT = httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0)
# Upper bound on percent-decoding rounds. Bounded to keep validation O(1) on
# adversarial input while still unwrapping arbitrarily nested escapes such as
# ``%252F`` (which Dify's URL router may fully decode).
_MAX_PERCENT_DECODE_ROUNDS = 8


def _fully_unquote_path(path: str) -> str:
    """Return ``path`` with nested percent escapes decoded until stable.

    The upstream Dify OpenAPI router decodes percent escapes before matching
    routes, so a path like ``oauth%252Fdevice`` resolves to ``/oauth/device``
    even though a single ``unquote`` still yields ``oauth%2Fdevice``. Security
    decisions (device OAuth blocklist and subpath sanity) must therefore be made
    on the fully decoded form, otherwise encoded separators sneak past them.
    """
    for _ in range(_MAX_PERCENT_DECODE_ROUNDS):
        decoded = unquote(path)
        if decoded == path:
            break
        path = decoded
    return path


def _is_blocked_device_oauth_path(path: str) -> bool:
    segments = [seg for seg in path.split("/") if seg]
    return len(segments) >= 2 and segments[0] == "oauth" and segments[1] == "device"


def _has_invalid_subpath(path: str) -> bool:
    if not path or path.startswith("/") or "//" in path:
        return True
    segments = path.split("/")
    return any(seg in {"", ".", ".."} for seg in segments)


def create_difyctl_router(
    *,
    inner_api_url: str,
    get_http_client: Callable[[], httpx.AsyncClient],
) -> APIRouter:
    """Build the stateless ``/difyctl`` router for the embedded tunnel ASGI app."""
    router = APIRouter(prefix="/difyctl", tags=["difyctl"])
    base_openapi_url = f"{inner_api_url.rstrip('/')}/openapi/v1"

    @router.api_route(
        "/openapi/v1/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    )
    async def proxy_openapi(path: str, request: Request) -> StreamingResponse:
        trusted_principal = request.scope.get(AGENT_STUB_TRUSTED_PRINCIPAL_SCOPE_KEY)
        if not isinstance(trusted_principal, AgentStubPrincipal):
            raise HTTPException(status_code=503, detail="Trusted Agent Stub tunnel principal is unavailable.")

        decoded_path = _fully_unquote_path(path)
        if _is_blocked_device_oauth_path(decoded_path):
            raise HTTPException(
                status_code=403,
                detail="Device OAuth endpoints are not accessible through dify-agent difyctl.",
            )
        # A residual ``%`` in the fully decoded path means an escape survived
        # decoding (invalid escape or nesting beyond our bound); an encoded
        # separator must never reach upstream, so reject it rather than forward
        # an ambiguous path. Encoded backslashes are treated the same way.
        if (
            _has_invalid_subpath(path)
            or _has_invalid_subpath(decoded_path)
            or "%" in decoded_path
            or "\\" in decoded_path
        ):
            raise HTTPException(
                status_code=403,
                detail="Invalid difyctl OpenAPI path.",
            )

        is_public_metadata = request.method == "GET" and path in _PUBLIC_METADATA_PATHS
        difyctl_token = ""
        if not is_public_metadata:
            difyctl_token = (trusted_principal.difyctl_token or "").strip()
            if not difyctl_token:
                raise HTTPException(
                    status_code=403,
                    detail="Dify CLI (difyctl) is not enabled for this Agent because no Personal Access Token is bound.",
                )

        outbound_headers: dict[str, str] = {}
        for header_name in _FORWARDED_REQUEST_HEADERS:
            header_value = request.headers.get(header_name)
            if header_value is not None:
                outbound_headers[header_name] = header_value

        if not is_public_metadata:
            outbound_headers["Authorization"] = f"Bearer {difyctl_token}"
            trace_id = trusted_principal.execution_context.trace_id
            if trace_id:
                outbound_headers["X-Trace-Id"] = trace_id

        target_url = f"{base_openapi_url}/{path}"
        if request.url.query:
            target_url = f"{target_url}?{request.url.query}"

        body = await request.body()
        client = get_http_client()
        upstream_request = client.build_request(
            method=request.method,
            url=target_url,
            headers=outbound_headers,
            content=body if body else None,
            timeout=_UPSTREAM_TIMEOUT,
        )

        try:
            upstream_response = await client.send(upstream_request, stream=True)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Failed to forward difyctl request to Dify OpenAPI: {exc}",
            ) from exc

        try:
            # Stream raw bytes via aiter_raw() to bypass httpx auto-decompression,
            # keeping upstream Content-Encoding and Content-Length valid verbatim.
            # Hop-by-hop headers are stripped centrally by tunnel/server.py.
            async def _stream_raw_body() -> AsyncIterator[bytes]:
                try:
                    async for chunk in upstream_response.aiter_raw():
                        if chunk:
                            yield chunk
                finally:
                    await upstream_response.aclose()

            response = StreamingResponse(_stream_raw_body(), status_code=upstream_response.status_code)
            for name, value in upstream_response.headers.multi_items():
                response.headers.append(name, value)
            return response
        except BaseException:
            await upstream_response.aclose()
            raise

    return router


__all__ = ["create_difyctl_router"]
