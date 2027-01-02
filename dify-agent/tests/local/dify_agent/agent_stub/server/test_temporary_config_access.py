"""Temporary Stub authority cannot become access to the Parent's configuration."""

import json
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from dify_agent.agent_stub.protocol.agent_stub import AgentStubConfigDownloadSource, AgentStubConfigPushRequest
from dify_agent.agent_stub.server.agent_stub_config import (
    AgentStubConfigRequestError,
    DifyApiAgentStubConfigRequestHandler,
)
from dify_agent.agent_stub.server.tokens.agent_stub import AgentStubPrincipal
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.layers.shell.layer import ShellSession
from dify_agent.runtime.context import Deps, Services


def context(*, bound: bool = True) -> DifyExecutionContextLayerConfig:
    return DifyExecutionContextLayerConfig.model_validate(
        {
            "tenant_id": "tenant",
            "user_id": "original-user",
            "agent_id": "parent-agent",
            "agent_mode": "agent_app",
            "invoke_from": "service-api",
            "temporary_call": {
                "call_id": str(uuid4()),
                "dispatch_token": str(uuid4()),
                "run_id": str(uuid4()) if bound else None,
            },
        }
    )


def principal(*, bound: bool = True) -> AgentStubPrincipal:
    return AgentStubPrincipal(context(bound=bound), None, ["agent_stub:connect"], "token")


def handler() -> DifyApiAgentStubConfigRequestHandler:
    return DifyApiAgentStubConfigRequestHandler("https://api.example", "private-key", "https://files.example")


def test_temporary_context_rejects_parent_version_and_hides_attempt_repr() -> None:
    value = context()
    for field, content in [("agent_config_version_id", "private-parent"), ("agent_config_version_kind", "draft")]:
        with pytest.raises(ValidationError, match="must not expose") as caught:
            DifyExecutionContextLayerConfig.model_validate(value.model_dump() | {field: content})
        assert str(value.temporary_call.dispatch_token) not in str(caught.value)
    assert str(value.temporary_call.dispatch_token) not in repr(value)


@pytest.mark.anyio
async def test_shell_stamps_actual_native_run_without_mutating_saved_config() -> None:
    saved = context().model_dump(mode="json")
    original_run = saved["temporary_call"]["run_id"]
    native_run = str(uuid4())
    async with httpx.AsyncClient(trust_env=False) as http:
        deps = Deps(
            layers={
                "shell": {"config": {"execution_context": "execution_context"}, "state": {}},
                "execution_context": {"config": saved, "state": {}},
            },
            services=Services(http, http),
            run_id=native_run,
        )
        result = ShellSession("shell", deps)._resolve_execution_context()
    assert result is not None
    assert result.temporary_call is not None
    assert str(result.temporary_call.run_id) == native_run
    assert saved["temporary_call"]["run_id"] == original_run


@pytest.mark.anyio
async def test_temporary_skill_download_routes_only_exact_signed_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    actor = principal()
    calls = []

    original_client = httpx.AsyncClient

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://api.example/inner/api/agent-call/temporary-skill-download"
        assert request.headers["X-Inner-Api-Key"] == "private-key"
        calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(
            200,
            json={
                "filename": "research.zip",
                "mime_type": "application/zip",
                "size": 12,
                "download_uri": "/files/tools/archive.zip?sign=fixed",
            },
        )

    def client(**kwargs) -> httpx.AsyncClient:
        return original_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr("dify_agent.agent_stub.server.agent_stub_config.httpx.AsyncClient", client)
    result = await handler().create_download_request(
        principal=actor, source=AgentStubConfigDownloadSource(kind="skill", name="research")
    )
    capability = actor.execution_context.temporary_call
    assert capability is not None
    assert calls == [
        (
            "/inner/api/agent-call/temporary-skill-download",
            {
                "call_id": str(capability.call_id),
                "dispatch_token": str(capability.dispatch_token),
                "run_id": str(capability.run_id),
                "name": "research",
            },
        )
    ]
    assert result.download_url == "https://files.example/files/tools/archive.zip?sign=fixed"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "operation,kwargs",
    [
        ("manifest", {}),
        ("get_prompt", {}),
        ("update_prompt", {"prompt": "overwrite"}),
        ("update_env", {"env_text": "PRIVATE=1"}),
        ("update_note", {"note": "overwrite"}),
        ("push", {"request": AgentStubConfigPushRequest()}),
        ("inspect_skill", {"name": "research"}),
        ("create_download_request", {"source": AgentStubConfigDownloadSource(kind="file", name="private.txt")}),
    ],
)
async def test_temporary_general_config_access_denied_before_network(operation, kwargs) -> None:
    owner = handler()
    methods = {
        "manifest": owner.manifest,
        "get_prompt": owner.get_prompt,
        "update_prompt": owner.update_prompt,
        "update_env": owner.update_env,
        "update_note": owner.update_note,
        "push": owner.push,
        "inspect_skill": owner.inspect_skill,
        "create_download_request": owner.create_download_request,
    }
    with pytest.raises(AgentStubConfigRequestError) as caught:
        await methods[operation](principal=principal(), **kwargs)
    assert caught.value.status_code == 403


@pytest.mark.anyio
async def test_unbound_temporary_run_cannot_download() -> None:
    with pytest.raises(AgentStubConfigRequestError) as caught:
        await handler().create_download_request(
            principal=principal(bound=False), source=AgentStubConfigDownloadSource(kind="skill", name="research")
        )
    assert caught.value.status_code == 403
