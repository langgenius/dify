"""Knowledge module behavior using actual native Agent hooks and tool dispatch."""

import json

import httpx
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from dify_agent.layers.knowledge.layer import Capability, Config, State, TEMPORARY_UNAVAILABLE_OBSERVATION
from dify_agent.layers.knowledge.client import DifyKnowledgeBaseClientError
from dify_agent.layers.execution_context.configs import DifyExecutionContextLayerConfig
from dify_agent.runtime.context import Deps, Services
from tests.local.dify_agent.module_support import invoke_native_tool


def config(*, eager=False, query="release", dataset="dataset"):
    return Config(
        sets=[
            {
                "id": "support",
                "name": "Support",
                "datasets": [{"id": dataset}],
                "query": {"mode": "user_query", "value": query} if eager else {"mode": "generated_query"},
                "retrieval": {"mode": "multiple", "top_k": 4},
            }
        ]
    )


def deps_for(client, config, state=None):
    identity = DifyExecutionContextLayerConfig(
        tenant_id="tenant",
        user_id="user",
        user_from="account",
        app_id="app",
        agent_mode="agent_app",
        invoke_from="web-app",
    )
    return Deps(
        layers={
            "knowledge": {"config": config.model_dump(mode="json"), "state": state or State().model_dump(mode="json")},
            "execution_context": {"config": identity.model_dump(mode="json"), "state": {}},
        },
        services=Services(client, client),
        run_id="test",
    )


@pytest.mark.anyio
async def test_eager_results_are_in_user_role_and_cache_uses_current_config():
    requests = []

    def handler(request):
        assert request.url.path == "/inner/api/knowledge/retrieve"
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "metadata": {"dataset_name": "Docs", "document_name": "Release", "score": 0.8},
                        "title": "Release",
                        "files": [],
                        "content": "Version notes",
                    }
                ],
                "usage": {},
            },
        )

    seen = []

    async def model(messages, info):
        assert info.function_tools == []
        seen.append(list(messages))
        return ModelResponse(parts=[TextPart("done")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        deps = deps_for(client, config(eager=True))
        for _ in range(2):
            await Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("knowledge")]).run(
                "question", deps=deps
            )
        assert len(requests) == 1
        assert requests[0]["caller"]["tenant_id"] == "tenant"
        assert requests[0]["dataset_ids"] == ["dataset"]
        prompts = [
            p.content for m in seen[0] if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, UserPromptPart)
        ]
        assert prompts[0] == "question"
        assert "Knowledge retrieval results" in prompts[1]
        assert "Version notes" in prompts[1]
        assert deps.layers["knowledge"]["state"]["eager_results"][0]["status"] == "success"
        old_fingerprint = deps.layers["knowledge"]["state"]["eager_config_fingerprint"]
        deps.layers["knowledge"]["config"] = config(eager=True, query="changed", dataset="new").model_dump(mode="json")
        await Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("knowledge")]).run(
            "question", deps=deps
        )
        assert len(requests) == 2
        assert requests[1]["query"] == "changed" and requests[1]["dataset_ids"] == ["new"]
        assert deps.layers["knowledge"]["state"]["eager_config_fingerprint"] != old_fingerprint
        assert not client.is_closed


@pytest.mark.anyio
@pytest.mark.parametrize(
    "query,status,expected",
    [
        ("release", 200, "No relevant knowledge base results"),
        ("   ", 200, "requires a non-empty query"),
        ("release", 429, "temporarily unavailable"),
    ],
)
async def test_generated_query_native_tool_preserves_local_validation_and_retry_policy(query, status, expected):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            status, json={"results": [], "usage": {}} if status == 200 else {"code": "busy", "message": "busy"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        deps = deps_for(client, config())

        def inspect(info):
            schema = info.function_tools[0].parameters_json_schema
            assert schema["properties"]["set_name"]["enum"] == ["Support"]
            assert set(schema["properties"]) == {"set_name", "query"}

        result = await invoke_native_tool(
            deps,
            Capability("knowledge").get_toolset(),
            "knowledge_base_search",
            {"set_name": "Support", "query": query},
            inspect=inspect,
        )
        assert expected in result.output
        assert len(requests) == (0 if not query.strip() else 1)


@pytest.mark.anyio
async def test_nonretryable_eager_failure_leaves_previous_cache_for_retry():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(404, json={"code": "dataset_not_found", "message": "missing"})
        )
    ) as client:
        deps = deps_for(client, config(eager=True), {"eager_config_fingerprint": "previous", "eager_results": []})

        async def model(messages, info):
            raise AssertionError("model must not execute after eager failure")

        with pytest.raises(DifyKnowledgeBaseClientError):
            await Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("knowledge")]).run(
                "question", deps=deps
            )
        assert deps.layers["knowledge"]["state"]["eager_config_fingerprint"] == "previous"


@pytest.mark.anyio
async def test_retryable_eager_failure_is_saved_as_user_observation():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(429, json={"code": "busy", "message": "busy"}))
    ) as client:
        deps = deps_for(client, config(eager=True))

        async def model(messages, info):
            assert any(
                TEMPORARY_UNAVAILABLE_OBSERVATION in str(p.content)
                for m in messages
                if isinstance(m, ModelRequest)
                for p in m.parts
                if isinstance(p, UserPromptPart)
            )
            return ModelResponse(parts=[TextPart("done")])

        await Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("knowledge")]).run(
            "question", deps=deps
        )
        state = State.model_validate(deps.layers["knowledge"]["state"])
        assert state.eager_results[0].status == "temporarily_unavailable"
        assert state.eager_config_fingerprint is not None


@pytest.mark.anyio
@pytest.mark.parametrize("enabled", [False, True])
async def test_generated_query_repeat_signal_is_local_to_each_run(enabled):
    queries = ["refund policy", "how long for returns?", "gift exceptions?", "with attachment?"]
    calls = []
    passage = {"metadata": {"document_id": "policy"}, "content": "Returns within 30 days"}
    exception = {**passage, "content": "Exception: gifts have 60 days"}

    def handler(request):
        query = json.loads(request.content)["query"]
        calls.append(query)
        results = {
            queries[0]: [passage],
            queries[1]: [{**passage, "metadata": {**passage["metadata"], "score": 0.9}}],
            queries[2]: [passage, exception],
            queries[3]: [{**passage, "files": [{"id": "new"}]}],
        }
        return httpx.Response(200, json={"results": results[query]})

    async def model(messages, info):
        outputs = [
            p.content for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)
        ]
        if len(outputs) < len(queries):
            args = {"set_name": "Support", "query": queries[len(outputs)]}
            return ModelResponse(parts=[ToolCallPart("knowledge_base_search", args, tool_call_id=str(len(outputs)))])
        assert "Text passages in this run" not in outputs[0]
        assert ("0 of 1 new" in outputs[1]) is enabled
        assert ("1 of 2 new" in outputs[2]) is enabled
        assert "Exception: gifts have 60 days" in outputs[2]
        assert "Text passages in this run" not in outputs[3]
        return ModelResponse(parts=[TextPart("done")])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cfg = config()
        if enabled:
            cfg.signal_repeated_results = True
        deps = deps_for(client, cfg)
        for _ in range(2):
            await Agent(FunctionModel(model), deps_type=Deps, capabilities=[Capability("knowledge")]).run(
                "question", deps=deps
            )
        assert calls == queries * 2
        assert deps.layers["knowledge"]["state"] == State().model_dump(mode="json")


def test_repeat_signal_respects_observation_budget():
    from dify_agent.layers.knowledge.client import DifyKnowledgeRetrieveResponse
    from dify_agent.layers.knowledge.layer import _format_observation

    response = DifyKnowledgeRetrieveResponse.model_validate({"results": [{"metadata": {}, "content": "A" * 20}]})
    cfg = config()
    cfg.max_result_content_chars = 20
    seen = set()
    full = _format_observation(response, cfg)
    cfg.max_observation_chars = len(full) - 1
    assert _format_observation(response, cfg, seen=seen) == _format_observation(response, cfg)
    assert not seen
    cfg.max_observation_chars = len(full)
    assert _format_observation(response, cfg, seen=seen) == full
    assert seen
    assert _format_observation(response, cfg, seen=seen) == full


def test_reordered_passages_and_newly_visible_exception():
    from dify_agent.layers.knowledge.client import DifyKnowledgeRetrieveResponse
    from dify_agent.layers.knowledge.layer import _format_observation

    cfg = config()
    cfg.max_result_content_chars = 32
    seen = set()
    passages = [{"metadata": {"segment_id": str(i)}, "title": f"Policy {i}", "content": f"Rule {i}"} for i in range(5)]
    passages[4]["content"] = "Standard returns within 30 days. Exception: gifts have 60 days."

    def render(rows):
        response = DifyKnowledgeRetrieveResponse.model_validate({"results": rows})
        output = _format_observation(response, cfg, seen=seen)
        assert all(f"Policy {i}" in output for i in range(5))
        return output

    assert "Exception" not in render(passages)
    assert "0 of 5 new" in render(passages[::-1])
    passages[4]["content"] = "Exception: gifts have 60 days."
    output = render(passages)
    assert "1 of 5 new" in output
    assert "Exception: gifts have 60 days." in output


@pytest.mark.parametrize(
    "first,second,repeated",
    [
        ({"id": "a"}, {"id": "a"}, True),
        ({"id": "a"}, {"id": "b"}, False),
        ({"id": "a", "size": 1}, {"id": "a", "size": 2}, False),
        ({}, {}, False),
    ],
)
def test_signed_preview_rotation(first, second, repeated):
    from dify_agent.layers.knowledge.client import DifyKnowledgeRetrieveResponse
    from dify_agent.layers.knowledge.layer import _format_observation

    seen = set()
    for index, fields in enumerate((first, second)):
        attachment = {**fields, "source_url": f"https://example.org/preview?sign={index}"}
        result = {"metadata": {}, "content": "Policy", "files": [attachment]}
        response = DifyKnowledgeRetrieveResponse.model_validate({"results": [result]})
        output = _format_observation(response, config(), seen=seen)
        assert response.results[0].files == [attachment]
        assert ("0 of 1 new" in output) == (index == 1 and repeated)
