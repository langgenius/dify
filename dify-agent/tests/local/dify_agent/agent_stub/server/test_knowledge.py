from __future__ import annotations

import asyncio
import base64
import io
import json
from dataclasses import dataclass
from uuid import uuid4

import httpx
import pytest
from fakeredis.aioredis import FakeRedis
from fastapi import FastAPI
from PIL import Image
from pydantic import ValidationError
from pydantic_ai.messages import BinaryContent, ModelRequest, ToolReturnPart, UserPromptPart

from dify_agent.adapters.shell.protocols import CompleteShellCommandResult
from dify_agent.agent_stub.server.knowledge import AgentStubKnowledgeHandler, _validate_thumbnail, project_result
from dify_agent.agent_stub.server.routes.agent_stub import create_agent_stub_http_router
from dify_agent.agent_stub.server.tokens.agent_stub import AgentStubPrincipal, AgentStubTokenCodec
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.layers.knowledge_fs.history import (
    HISTORICAL_EVIDENCE,
    IMAGE_MARKER,
    without_historical_knowledge_evidence,
)
from dify_agent.layers.knowledge_fs.session import KnowledgeFsDelivery
from dify_agent.protocol.knowledge_fs import (
    KnowledgeFsBinding,
    KnowledgeFsCitation,
    KnowledgeFsCommand,
    KnowledgeFsCommandResult,
    KnowledgeFsError,
    KnowledgeFsPrepareRequest,
    KnowledgeFsPreparedRequest,
)
from dify_agent.storage.redis_keys import run_cancel_intent_key, run_record_key
from dify_agent.runtime.context import Deps
from dify_agent.storage.redis_knowledge_sessions import RedisKnowledgeSessionStore

SPACE = "00000000-0000-4000-8000-000000000001"
NODE = "00000000-0000-4000-8000-000000000002"
DOCUMENT = "00000000-0000-4000-8000-000000000003"
RECEIPT = "kfs_" + "a" * 32
BINDING = KnowledgeFsBinding(id="docs", control_space_id=SPACE, name="产品")
CONTEXT = DifyExecutionContextLayerConfig(
    tenant_id="tenant",
    app_id="app",
    user_id="account",
    user_from="account",
    agent_id="agent",
    agent_config_version_id="snapshot",
    agent_config_version_kind="snapshot",
    agent_mode="agent_app",
    invoke_from="published",
)
CITATION = KnowledgeFsCitation(
    id=RECEIPT,
    control_space_id=SPACE,
    space_name="产品",
    node_id=NODE,
    document_asset_id=DOCUMENT,
    artifact_hash="a" * 64,
    parse_artifact_id="parse",
    document_version=1,
    document_title="产品介绍.pdf",
)


def command(name="spaces", **kwargs):
    return KnowledgeFsCommand(command_id=uuid4(), command=name, **kwargs)


async def session_fixture():
    redis = FakeRedis()
    store = RedisKnowledgeSessionStore(redis)
    await redis.set(run_record_key(store.prefix, "run"), json.dumps({"status": "running"}))
    session = await store.create(
        run_id="run", execution_context=CONTEXT, bindings=[BINDING], agent_supports_vision=True
    )
    return redis, store, session


def delivery(cmd=None, **kwargs):
    cmd = cmd or command()
    return KnowledgeFsDelivery(
        result=KnowledgeFsCommandResult(command_id=cmd.command_id, command=cmd.command, citations=[CITATION], **kwargs)
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"command": "write", "path": "/knowledge/a"},
        {"command": "spaces", "tenant_id": "other"},
        {"command": "search", "space": "docs", "query": "x", "url": "http://evil"},
        *[
            {"command": "cat", "space": "docs", "path": path}
            for path in ["/sources", "/knowledge/../a", "/knowledge/%2e%2e/a", "/knowledge//a", "/knowledge/a?token=x"]
        ],
        {"command": "open", "space": "docs", "node_id": "not-a-uuid"},
        {"command": "image", "space": "docs", "item_id": "image-1"},
        {"command": "search", "space": "docs", "query": "x", "limit": 51},
        {"command": "spaces", "query": None},
    ],
)
def test_read_only_command_rejects_privileged_or_ambiguous_arguments(payload):
    with pytest.raises(ValidationError):
        KnowledgeFsCommand.model_validate({"command_id": str(uuid4()), **payload})


@pytest.mark.parametrize(
    "name,args",
    [
        ("spaces", {}),
        ("capabilities", {}),
        ("search", {"query": "Hello"}),
        ("ls", {"path": "/knowledge"}),
        ("tree", {"path": "/knowledge", "depth": 4}),
        ("find", {"path": "/knowledge", "query": "manual"}),
        ("grep", {"path": "/knowledge", "query": "值"}),
        ("cat", {"path": "/knowledge/a", "limit": 50}),
        ("stat", {"path": "/knowledge/a"}),
        ("diff", {"old_path": "/knowledge/a", "new_path": "/knowledge/b"}),
        ("open", {"node_id": NODE}),
        ("images", {"receipt_id": RECEIPT}),
        ("image", {"receipt_id": RECEIPT, "item_id": "img"}),
    ],
)
def test_every_command_survives_private_envelope_serialization(name, args):
    cmd = command(name, **({"space": "docs"} if name != "spaces" else {}), **args)
    request = KnowledgeFsPrepareRequest(execution_context=CONTEXT, bindings=[BINDING], command=cmd)
    restored = KnowledgeFsPrepareRequest.model_validate_json(request.model_dump_json(exclude_unset=True))
    assert restored == request


def test_redis_atomic_replay_concurrency_time_budget_and_scope():
    async def scenario():
        redis, store, session = await session_fixture()
        await store.reserve(session, "one")
        await store.reserve(session, "two")
        with pytest.raises(KnowledgeFsError, match="concurrently"):
            await store.reserve(session, "three")
        await store.release(session, "one")
        with pytest.raises(KnowledgeFsError, match="already executed"):
            await store.reserve(session, "one")
        await store.release(session, "two")
        await store.deliver(session, delivery())
        assert await store.citation(session, RECEIPT) == CITATION
        assert len(await store.drain(session)) == 1
        assert await store.drain(session) == []
        other = await store.create(
            run_id="run", execution_context=CONTEXT, bindings=[BINDING], agent_supports_vision=True
        )
        with pytest.raises(KnowledgeFsError, match="another run"):
            await store.citation(other, RECEIPT)
        resumed = await store.create(
            run_id="run",
            execution_context=CONTEXT,
            bindings=[BINDING],
            agent_supports_vision=True,
            resume_budget_id=session.budget_id,
        )
        assert await store.citation(resumed, RECEIPT) == CITATION
        with pytest.raises(KnowledgeFsError, match="scope changed"):
            await store.create(
                run_id="run",
                execution_context=CONTEXT,
                bindings=[BINDING],
                agent_supports_vision=False,
                resume_budget_id=session.budget_id,
            )
        await redis.hset(store._key("budget", session.budget_id), "time_ms", 600000)
        with pytest.raises(KnowledgeFsError, match="budget exhausted"):
            await store.reserve(session, "next")
        await store.close(session)
        with pytest.raises(KnowledgeFsError, match="expired"):
            await store.refresh(session)
        await redis.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("counter,value", [("commands", 64), ("bytes", 1024 * 1024), ("images", 8)])
def test_aggregate_budgets_are_enforced(counter, value):
    async def scenario():
        redis, store, session = await session_fixture()
        await redis.hset(store._key("budget", session.budget_id), counter, value)
        with pytest.raises(KnowledgeFsError):
            if counter == "commands":
                await store.reserve(session, "next")
            else:
                item = delivery()
                if counter == "images":
                    item.image_base64 = "YQ=="
                await store.deliver(session, item)
        assert await store.drain(session) == []
        await redis.aclose()

    asyncio.run(scenario())


def test_stub_http_to_private_api_round_trip_never_exposes_capabilities():
    async def scenario():
        redis, store, session = await session_fixture()
        requests = []

        async def upstream(request):
            requests.append(request)
            if request.url.path.endswith("/prepare"):
                parsed = KnowledgeFsPrepareRequest.model_validate_json(request.content)
                assert parsed.command.query == "你好"
                assert request.headers["X-Inner-Api-Key"] == "private-secret"
                return httpx.Response(
                    200,
                    json={
                        "operation": "retrieveEvidence",
                        "url": "http://kfs/retrieve",
                        "method": "POST",
                        "headers": {"Authorization": "Bearer private-capability"},
                        "binding": BINDING.model_dump(),
                    },
                )
            assert request.headers["Authorization"] == "Bearer private-capability"
            return httpx.Response(
                200,
                json={
                    "mode": "fast",
                    "items": [
                        {
                            "nodeId": NODE,
                            "text": "正文",
                            "score": 0.9,
                            "citation": {
                                "artifactHash": "a" * 64,
                                "documentAssetId": DOCUMENT,
                                "documentVersion": 1,
                                "parseArtifactId": "parse",
                            },
                        }
                    ],
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as network:
            handler = AgentStubKnowledgeHandler(lambda: store, lambda: network, "http://api", "private-secret")
            codec = AgentStubTokenCodec.from_server_secret(base64.urlsafe_b64encode(b"x" * 32).rstrip(b"=").decode())
            app = FastAPI()
            app.include_router(create_agent_stub_http_router(codec, knowledge_request_handler=handler))
            token = codec.encode_connection_token(CONTEXT, session_id=session.id)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://stub") as client:
                cmd = command("search", space="docs", query="你好")
                body = cmd.model_dump(mode="json", exclude_unset=True)
                response = await client.post(
                    "/agent-stub/knowledge/commands", json=body, headers={"Authorization": f"Bearer {token}"}
                )
                assert response.status_code == 200, response.text
                assert response.json()["citations"][0]["document_version"] == 1
                assert "private-" not in response.text and '"score"' not in response.text
                replay = await client.post(
                    "/agent-stub/knowledge/commands", json=body, headers={"Authorization": f"Bearer {token}"}
                )
                assert replay.status_code == 409
                invalid = await client.post(
                    "/agent-stub/knowledge/commands",
                    json={**body, "namespace_id": "other"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert invalid.status_code == 422
                too_large = await client.post(
                    "/agent-stub/knowledge/commands", content=b"x" * 25000, headers={"Authorization": f"Bearer {token}"}
                )
                assert too_large.status_code == 413
                unauth = await client.post("/agent-stub/knowledge/commands", json=body)
                assert unauth.status_code == 401
                assert len(requests) == 2
        await redis.aclose()

    asyncio.run(scenario())


def test_cancellation_closes_upstream_and_delivers_no_late_evidence():
    async def scenario():
        redis, store, session = await session_fixture()
        started, closed = asyncio.Event(), asyncio.Event()

        async def upstream(request):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            handler = AgentStubKnowledgeHandler(lambda: store, lambda: client, "http://api", "secret")
            principal = AgentStubPrincipal(CONTEXT, session.id, [], "token")
            task = asyncio.create_task(handler.execute(principal, command()))
            await started.wait()
            await redis.xadd(run_cancel_intent_key(store.prefix, session.run_id), {"reason": "cancel"})
            with pytest.raises(KnowledgeFsError, match="no longer active"):
                await asyncio.wait_for(task, 2)
            assert closed.is_set()
            assert await store.drain(session) == []
        await redis.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("image_format", "media_type"), [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")]
)
def test_thumbnail_accepts_static_images(image_format, media_type):
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, format=image_format)
    pixels = buffer.getvalue()
    assert _validate_thumbnail(pixels, media_type) == (pixels, media_type)


@pytest.mark.parametrize(("image_format", "media_type"), [("PNG", "image/png"), ("WEBP", "image/webp")])
def test_thumbnail_rejects_animated_images(image_format, media_type):
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(
        buffer,
        format=image_format,
        save_all=True,
        append_images=[Image.new("RGB", (2, 2), "blue")],
        duration=100,
        loop=0,
    )
    with pytest.raises(KnowledgeFsError) as exc:
        _validate_thumbnail(buffer.getvalue(), media_type)
    assert exc.value.code == "KNOWLEDGE_IMAGE_UNSAFE"


def test_thumbnail_limits_and_history_preserve_user_images_not_old_evidence():
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, format="PNG")
    pixels = buffer.getvalue()
    assert _validate_thumbnail(pixels, "image/png") == (pixels, "image/png")
    with pytest.raises(KnowledgeFsError):
        _validate_thumbnail(pixels, "image/jpeg")
    buffer = io.BytesIO()
    Image.new("RGB", (4097, 1)).save(buffer, format="PNG")
    with pytest.raises(KnowledgeFsError):
        _validate_thumbnail(buffer.getvalue(), "image/png")
    user_image = BinaryContent(data=pixels, media_type="image/png")
    evidence_image = BinaryContent(
        data=pixels, media_type="image/png", vendor_metadata={"dify_knowledge_fs_evidence": True}
    )
    history = [
        ModelRequest(
            parts=[
                ToolReturnPart(
                    tool_name="shell_run",
                    content="old private evidence",
                    metadata={"knowledge_fs_citations": [CITATION.model_dump()]},
                ),
                UserPromptPart(content=[IMAGE_MARKER, evidence_image, user_image, "user text"]),
            ]
        )
    ]
    clean = without_historical_knowledge_evidence(history)
    assert clean[0].parts[0].content == HISTORICAL_EVIDENCE
    assert clean[0].parts[1].content == [user_image, "user text"]
    assert history[0].parts[0].content == "old private evidence"


def test_search_receipt_without_parse_id_reopens_and_pins_provenance():
    plan = KnowledgeFsPreparedRequest(operation="openNodeKnowledgeFs", binding=BINDING)
    previous = CITATION.model_copy(update={"parse_artifact_id": None})
    raw = {
        "citation": {
            "artifactHash": CITATION.artifact_hash,
            "documentAssetId": DOCUMENT,
            "documentVersion": 1,
            "documentTitle": "产品介绍.pdf",
            "parseArtifactId": "parse",
        },
        "node": {"id": NODE, "text": "evidence"},
    }
    result = project_result(command("open", space="docs", receipt_id=RECEIPT), plan, raw, previous)
    assert result.citations[0] == CITATION
    raw["citation"]["artifactHash"] = "b" * 64
    with pytest.raises(KnowledgeFsError, match="Document changed"):
        project_result(command("open", space="docs", receipt_id=RECEIPT), plan, raw, previous)


@dataclass(frozen=True)
class _RunCtx:
    """The run-context fields the KnowledgeFS capability reads around one run."""

    deps: Deps
    prompt: str


def _remote_result(output: str) -> CompleteShellCommandResult:
    return CompleteShellCommandResult(
        job_id="job",
        status="exited",
        done=True,
        exit_code=0,
        output=output,
        output_complete=True,
        incomplete_reason=None,
        offset=len(output),
    )


def knowledge_capability(store, client, *, agent_supports_vision=False, **services):
    from dify_agent.layers.knowledge_fs.layer import Capability, Config
    from dify_agent.layers.shell.layer import ShellSession
    from dify_agent.runtime.context import Services

    deps = Deps(
        layers={
            "execution_context": {"config": CONTEXT.model_dump(mode="json"), "state": {}},
            "shell": {"config": {}, "state": {}},
            "knowledge_fs": {
                "config": Config(spaces=[BINDING], agent_supports_vision=agent_supports_vision).model_dump(mode="json"),
                "state": {},
            },
        },
        services=Services(
            client,
            client,
            agent_stub_api_base_url="http://stub",
            agent_stub_token_factory=lambda *args, **kwargs: "secret-jwe",
            knowledge_session_store=store,
            **services,
        ),
        run_id="run",
    )
    shell = ShellSession("shell", deps)
    deps.resources.shells["shell"] = shell
    return Capability("knowledge_fs"), shell, _RunCtx(deps=deps, prompt="inspect evidence")


def test_real_layer_delivers_images_as_model_parts_and_cleans_up(monkeypatch):
    from unittest.mock import AsyncMock
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel
    from dify_agent.layers.shell.layer import ShellSession

    async def scenario():
        redis, store, _ = await session_fixture()
        remote = AsyncMock(
            side_effect=[
                _remote_result("1\n"),
                _remote_result(delivery().result.model_dump_json()),
            ]
        )
        monkeypatch.setattr(ShellSession, "run_remote_script", remote)
        async with httpx.AsyncClient() as client:
            capability, shell, ctx = knowledge_capability(store, client, agent_supports_vision=True)
            session_ids = []

            async def handler():
                assert remote.await_count == 2
                assert await capability.observe("no command") == "no command"
                session = capability._session
                assert session is not None
                buffer = io.BytesIO()
                Image.new("RGB", (2, 2)).save(buffer, format="PNG")
                await store.deliver(
                    session,
                    KnowledgeFsDelivery(
                        result=delivery().result,
                        image_base64=base64.b64encode(buffer.getvalue()).decode(),
                        image_media_type="image/png",
                    ),
                )
                agent = Agent(TestModel(call_tools=["evidence"]))

                @agent.tool_plain
                async def evidence():
                    return await shell._observe_knowledge("shell output")

                result = await agent.run("inspect evidence")
                parts = [part for message in result.all_messages() for part in message.parts]
                assert any(
                    isinstance(part, ToolReturnPart) and part.metadata.get("knowledge_fs_citations") for part in parts
                )
                assert any(
                    isinstance(part, UserPromptPart)
                    and isinstance(part.content, list)
                    and any(isinstance(content, BinaryContent) for content in part.content)
                    for part in parts
                )
                session_ids.append(session.id)
                assert shell.agent_stub_session_id == session.id
                return result

            await capability.wrap_run(ctx, handler=handler)
            assert "secret" not in json.dumps(ctx.deps.layers["knowledge_fs"]["state"])
        assert shell.agent_stub_session_id is None and shell.knowledge_observation is None
        with pytest.raises(KnowledgeFsError, match="expired"):
            await store.load(session_ids[0])
        await redis.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("protocol", "gateway_output", "error"),
    [
        ("old-cli", "", "KNOWLEDGE_CLI_OUTDATED"),
        ("1", "not-json", "KNOWLEDGE_GATEWAY_UNAVAILABLE"),
        ("1", "error-envelope", "KNOWLEDGE_GATEWAY_UNAVAILABLE"),
    ],
)
def test_layer_preflight_rejects_incompatible_deployments_and_closes_lease(
    monkeypatch, protocol, gateway_output, error
):
    from unittest.mock import AsyncMock
    from dify_agent.layers.shell.layer import ShellSession

    async def scenario():
        redis, store, _ = await session_fixture()
        output = gateway_output
        if output == "error-envelope":
            output = KnowledgeFsCommandResult(
                command="spaces", command_id=uuid4(), status="error", code="KNOWLEDGE_CONTEXT_INVALID"
            ).model_dump_json()
        remote = AsyncMock(
            side_effect=[
                _remote_result(protocol),
                _remote_result(output),
            ]
        )
        monkeypatch.setattr(ShellSession, "run_remote_script", remote)
        handler = AsyncMock()
        async with httpx.AsyncClient() as client:
            capability, shell, ctx = knowledge_capability(store, client)
            with pytest.raises(KnowledgeFsError) as raised:
                await capability.wrap_run(ctx, handler=handler)
        assert raised.value.code == error
        handler.assert_not_awaited()
        assert capability._session is None
        assert shell.agent_stub_session_id is None
        assert shell.knowledge_observation is None
        await redis.aclose()

    asyncio.run(scenario())


def test_investigation_ledger_survives_delivery_cleanup_and_hitl_resume():
    from dify_agent.protocol.knowledge_investigation import KnowledgeAttempt

    async def scenario():
        redis, store, session = await session_fixture()
        await store.begin_investigation(session, "Original user question")
        cmd = command("search", space="docs", query="first rewrite")
        attempt = KnowledgeAttempt(
            command_id=cmd.command_id,
            control_space_id=SPACE,
            command="search",
            query=cmd.query,
            outcome="empty",
            started_at_ms=1,
            elapsed_ms=5,
        )
        await store.record_attempt(session, attempt)
        await store.record_attempt(session, attempt.model_copy(update={"outcome": "error"}))
        await store.deliver(session, delivery(cmd))
        await store.drain(session)
        await store.close(session)
        resumed = await store.create(
            run_id="run",
            execution_context=CONTEXT,
            bindings=[BINDING],
            agent_supports_vision=True,
            resume_budget_id=session.budget_id,
        )
        await store.begin_investigation(resumed, "")
        query, attempts = await store.investigation(resumed)
        assert query == "Original user question"
        assert len(attempts) == 1 and attempts[0].outcome == "empty" and attempts[0].delivered
        fresh = await store.create(
            run_id="run", execution_context=CONTEXT, bindings=[BINDING], agent_supports_vision=True
        )
        assert await store.investigation(fresh) == ("", [])
        await redis.aclose()

    asyncio.run(scenario())


def test_knowledge_handler_records_errors_without_turning_them_into_delivered_evidence():
    async def scenario():
        redis, store, session = await session_fixture()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503))) as client:
            handler = AgentStubKnowledgeHandler(lambda: store, lambda: client, "http://api", "secret")
            with pytest.raises(KnowledgeFsError):
                await handler.execute(
                    AgentStubPrincipal(CONTEXT, session.id, [], "token"),
                    command("search", space="docs", query="refund"),
                )
        _, attempts = await store.investigation(session)
        assert len(attempts) == 1
        assert attempts[0].outcome == "error" and not attempts[0].delivered
        assert attempts[0].evidence == "" and attempts[0].code
        await redis.aclose()

    asyncio.run(scenario())


def test_final_report_retries_with_stable_identity_after_session_close():
    from dify_agent.protocol.knowledge_investigation import KnowledgeAttempt

    async def scenario():
        redis, store, session = await session_fixture()
        await store.begin_investigation(session, "refund")
        await store.record_attempt(
            session,
            KnowledgeAttempt(
                command_id=uuid4(),
                control_space_id=SPACE,
                command="search",
                query="refund",
                outcome="empty",
                started_at_ms=1,
                elapsed_ms=5,
            ),
        )
        await store.close(session)
        requests = []

        def respond(request):
            requests.append(json.loads(request.content))
            assert request.headers["X-Inner-Api-Key"] == "private"
            return httpx.Response(503 if len(requests) == 1 else 202)

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            capability, _, ctx = knowledge_capability(
                store, client, inner_api_url="http://api", inner_api_key="private"
            )
            capability._store = store
            capability._investigation_session = session
            await capability.publish_investigation(ctx.deps.services, status="completed", answer="No answer found")
        assert len(requests) == 2 and requests[0] == requests[1]
        assert requests[0]["query"] == "refund"
        assert "private" not in json.dumps(requests)
        await redis.aclose()

    asyncio.run(scenario())


def test_knowledge_session_handles_temporary_call_and_authority_in_execution_context():
    from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
    from dify_agent.layers.execution_context.configs import AgentCallFileAuthority, TemporaryCallCapability

    async def scenario():
        redis = FakeRedis()
        store = RedisKnowledgeSessionStore(redis)
        await redis.set(run_record_key(store.prefix, "run-temp"), json.dumps({"status": "running"}))
        base = DifyExecutionContextLayerConfig(
            tenant_id=CONTEXT.tenant_id,
            user_id=CONTEXT.user_id,
            user_from=CONTEXT.user_from,
            app_id=CONTEXT.app_id,
            agent_mode="agent_app",
            invoke_from="debugger",
        )
        temp_ctx = base.model_copy(
            update={
                "temporary_call": TemporaryCallCapability(call_id=uuid4(), dispatch_token=uuid4()),
                "agent_call_authority": AgentCallFileAuthority(run_id=str(uuid4()), capability="cap.sig"),
            }
        )
        session = await store.create(
            run_id="run-temp", execution_context=temp_ctx, bindings=[BINDING], agent_supports_vision=False
        )
        resumed = await store.create(
            run_id="run-temp-2",
            execution_context=base.model_copy(
                update={
                    "temporary_call": TemporaryCallCapability(call_id=uuid4(), dispatch_token=uuid4()),
                }
            ),
            bindings=[BINDING],
            agent_supports_vision=False,
            resume_budget_id=session.budget_id,
        )
        assert resumed.budget_id == session.budget_id
        await redis.aclose()

    asyncio.run(scenario())
