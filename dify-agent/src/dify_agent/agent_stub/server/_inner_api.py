"""Shared inner-API HTTP helpers and status-bearing errors for Agent Stub server handlers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import httpx


class AgentStubHttpError(RuntimeError):
    """Base error carrying an HTTP ``status_code`` and response ``detail``."""

    status_code: int
    detail: object

    def __init__(self, status_code: int, detail: object) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(str(detail))


async def request_inner_api_json(
    *,
    method: str,
    inner_api_url: str,
    inner_api_key: str,
    path: str,
    timeout: httpx.Timeout | float,
    error_cls: type[AgentStubHttpError],
    request_label: str,
    params: Mapping[str, str] | None = None,
    json: Mapping[str, Any] | None = None,
    client_factory: Callable[..., httpx.AsyncClient] = httpx.AsyncClient,
) -> object:
    """Call a Dify inner API endpoint and return parsed JSON or raise ``error_cls``."""
    url = f"{inner_api_url.rstrip('/')}{path}"
    request_kwargs: dict[str, Any] = {
        "headers": {"X-Inner-Api-Key": inner_api_key},
    }
    if params is not None:
        request_kwargs["params"] = dict(params)
    if json is not None:
        request_kwargs["json"] = dict(json)

    async with client_factory(timeout=timeout, follow_redirects=True, trust_env=False) as client:
        try:
            response = await client.request(method, url, **request_kwargs)
        except httpx.TimeoutException as exc:
            raise error_cls(504, f"{request_label} timed out") from exc
        except httpx.RequestError as exc:
            raise error_cls(502, f"{request_label} failed: {exc}") from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise error_cls(502, f"{request_label} returned invalid JSON") from exc

    if response.is_error:
        detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
        raise error_cls(response.status_code, detail)
    return payload
