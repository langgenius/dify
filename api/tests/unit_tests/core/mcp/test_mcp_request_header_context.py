"""MCP ``{{request.headers.*}}`` placeholders must resolve from the forwarded caller context.

The Agent inner tool path has no Flask request context, so the caller's headers travel with the
execution context and are handed to the MCP client as a plain mapping.
"""

from __future__ import annotations

from core.mcp.mcp_client import MCPClient
from core.mcp.request_headers import (
    INNER_REQUEST_HEADERS_HEADER,
    decode_request_headers,
    encode_request_headers,
)

SERVER_URL = "https://mcp.example.test/mcp"


def test_placeholders_resolve_from_header_context_without_request_context() -> None:
    client = MCPClient(
        server_url=SERVER_URL,
        headers={"X-Api-Key": "{{request.headers.X-Api-Key}}"},
        header_context={"X-Api-Key": "caller-secret"},
    )

    assert client.headers["X-Api-Key"] == "caller-secret"


def test_placeholder_lookup_is_case_insensitive() -> None:
    client = MCPClient(
        server_url=SERVER_URL,
        headers={"Authorization": "Bearer {{ request.headers.x-api-key }}"},
        header_context={"X-API-Key": "caller-secret"},
    )

    assert client.headers["Authorization"] == "Bearer caller-secret"


def test_missing_placeholder_resolves_to_empty_string() -> None:
    client = MCPClient(
        server_url=SERVER_URL,
        headers={"X-Api-Key": "{{request.headers.X-Missing}}"},
        header_context={"X-Api-Key": "caller-secret"},
    )

    assert client.headers["X-Api-Key"] == ""


def test_without_any_context_placeholders_are_left_alone() -> None:
    client = MCPClient(server_url=SERVER_URL, headers={"X-Api-Key": "{{request.headers.X-Api-Key}}"})

    assert client.headers["X-Api-Key"] == "{{request.headers.X-Api-Key}}"


def test_encode_decode_round_trip_lowercases_names() -> None:
    encoded = encode_request_headers({"X-Api-Key": "caller-secret", "Accept": "application/json"})

    assert encoded is not None
    assert decode_request_headers(encoded) == {"x-api-key": "caller-secret", "accept": "application/json"}


def test_encode_returns_none_when_there_is_nothing_to_send() -> None:
    assert encode_request_headers(None) is None
    assert encode_request_headers({}) is None


def test_decode_ignores_malformed_or_foreign_payloads() -> None:
    assert decode_request_headers(None) is None
    assert decode_request_headers("") is None
    assert decode_request_headers("not json") is None
    assert decode_request_headers('["X-Api-Key"]') is None


def test_decode_drops_non_string_values() -> None:
    assert decode_request_headers('{"X-Api-Key": "v", "N": 1, "B": true}') == {"x-api-key": "v"}


def test_decode_drops_credentials_that_must_not_reach_an_mcp_server() -> None:
    payload = '{"Authorization": "Bearer secret", "Cookie": "a=b", "X-Api-Key": "v"}'

    assert decode_request_headers(payload) == {"x-api-key": "v"}


def test_inner_header_name_is_stable() -> None:
    assert INNER_REQUEST_HEADERS_HEADER == "X-Dify-Request-Headers"
