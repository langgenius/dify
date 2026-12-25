from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import pytest
from cryptography.fernet import Fernet
from dify_agent.layers.dify_core_tools import DifyCoreToolsLayerConfig
from dify_agent.protocol import CreateRunRequest
from flask import Flask, request

from clients.agent_backend import redact_run_request_for_log
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.mcp.mcp_client import MCPClient
from libs.flask_utils import preserve_flask_contexts
from services.agent.mcp_header_bindings import MCPHeaderBindings
from services.errors.agent_inner import AgentToolInvocationFailedError
from tests.helpers.unit.knowledge_agent import FakeRedis


def _caller() -> DifyRunContext:
    return DifyRunContext(
        tenant_id="tenant",
        app_id="app",
        user_id="user",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.SERVICE_API,
    )


def _run(*providers: str) -> CreateRunRequest:
    tools = [{"provider_type": "mcp", "provider_id": provider, "tool_name": "find"} for provider in providers]
    return CreateRunRequest.model_validate(
        {"composition": {"layers": [{"name": "core_tools", "config": {"tools": tools}}]}}
    )


def _refs(run: CreateRunRequest) -> list[str]:
    config = DifyCoreToolsLayerConfig.model_validate(run.composition.layers[0].config)
    return [tool.mcp_header_token for tool in config.tools if tool.mcp_header_token is not None]


def _bindings(cache: FakeRedis) -> MCPHeaderBindings:
    cipher = Fernet(Fernet.generate_key())
    return MCPHeaderBindings(
        cache,
        lambda _, text: cipher.encrypt(text.encode()).decode(),
        lambda _, sealed: cipher.decrypt(sealed.encode()).decode(),
    )


def _templates(_tenant: str, provider: str) -> dict[str, str]:
    return {"X-Result": "{{request.headers.X-" + provider + "}}", "X-Optional": "{{request.headers.X-Missing}}"}


# spec: agent-v2-backend-composition/resolve-only-the-selected-provider-s-caller-headers
def test_provider_isolation_across_worker_and_callback() -> None:
    app = Flask(__name__)
    caller = _caller()
    cache = FakeRedis()
    store = _bindings(cache)
    original = _run("Blue", "Green", "Blue")
    results: list[dict[str, str]] = []

    def worker() -> None:
        with preserve_flask_contexts(app, context):
            with store.bind(original, caller, request.headers, _templates) as run:
                blue, green, alias = _refs(run)
                assert blue == alias
                assert green != blue
                assert "fixture-" not in run.model_dump_json()
                assert blue not in str(redact_run_request_for_log(run))
                assert "fixture-" not in str(cache.values)
                assert len(cache.values) == 2
                assert all(ttl > 0 for ttl in cache.expiries.values())
                with app.test_request_context(headers={"X-Missing": "internal"}):
                    for provider, token in (("Blue", blue), ("Green", green)):
                        values = store.load(caller, provider, token)
                        assert len(values) == 1
                        client = MCPClient(
                            "https://example.org/mcp", headers=_templates("tenant", provider), caller_headers=values
                        )
                        results.append(client.headers)

    with app.test_request_context(headers={"X-Blue": "fixture-a", "X-Green": "fixture-b", "X-Other": "fixture-c"}):
        context = copy_context()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(worker).result(timeout=10)
    assert results == [{"X-Result": "fixture-a", "X-Optional": ""}, {"X-Result": "fixture-b", "X-Optional": ""}]
    assert not cache.values
    assert not _refs(original)


# spec: agent-v2-backend-composition/refuse-an-unavailable-caller-binding
def test_expiry_and_scope_mismatch_fail_closed() -> None:
    cache = FakeRedis()
    store = _bindings(cache)
    caller = _caller()
    with store.bind(_run("Blue"), caller, {"X-Blue": "fixture-a"}, _templates) as run:
        (token,) = _refs(run)
        for field in ("tenant_id", "app_id", "user_id"):
            with pytest.raises(AgentToolInvocationFailedError):
                store.load(caller.model_copy(update={field: "other"}), "Blue", token)
        with pytest.raises(AgentToolInvocationFailedError):
            store.load(caller, "Green", token)
        cache.lapse(next(iter(cache.values)))
        with pytest.raises(AgentToolInvocationFailedError):
            store.load(caller, "Blue", token)


def test_overlapping_turns_revoke_independently_even_on_error() -> None:
    cache = FakeRedis()
    store = _bindings(cache)
    caller = _caller()
    with store.bind(_run("Blue"), caller, {"X-Blue": "fixture-a"}, _templates) as first:
        (a,) = _refs(first)
        revoked: list[str] = []

        def stop_second_turn() -> None:
            with store.bind(_run("Blue"), caller, {}, _templates) as second:
                (b,) = _refs(second)
                assert store.load(caller, "Blue", b) == {}
                revoked.append(b)
                raise RuntimeError("stopped")

        with pytest.raises(RuntimeError, match="stopped"):
            stop_second_turn()
        with pytest.raises(AgentToolInvocationFailedError):
            store.load(caller, "Blue", revoked[0])
        assert store.load(caller, "Blue", a) == {"X_BLUE": "fixture-a"}
    assert not cache.values


def test_static_configuration_needs_no_new_wire_field_or_cache_entry() -> None:
    cache = FakeRedis()
    original = _run("Blue")
    with _bindings(cache).bind(original, _caller(), {}, lambda *_: {"X-Result": "constant"}) as run:
        assert run is original
        assert "mcp_header_token" not in run.model_dump_json()
        assert not cache.values


def test_partial_setup_failure_revokes_previously_created_bindings() -> None:
    cache = FakeRedis()
    store = _bindings(cache)

    def templates(tenant: str, provider: str) -> dict[str, str]:
        if provider == "Green":
            assert len(cache.values) == 1
            raise ValueError("configuration unavailable")
        return _templates(tenant, provider)

    with (
        pytest.raises(ValueError, match="configuration unavailable"),
        store.bind(_run("Blue", "Green"), _caller(), {"X-Blue": "fixture-a"}, templates),
    ):
        pytest.fail("should not dispatch a partially prepared run")
    assert not cache.values
