"""Exercise fixed HTTP serialization and fail-closed authority/error boundaries."""

import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from dify_agent.layers.agent_call.client import (
    ActionableDelivery,
    AgentCallAction,
    AgentCallClient,
    AgentCallClientError,
    parse_delivery,
)
from dify_agent.layers.agent_call.configs import AgentCallLayerConfig


def test_fixed_gateway_authority_is_hidden_and_cannot_be_overridden():
    async def exercise():
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json={"call_id": "call"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = AgentCallClient("https://inner.example/", "inner-secret", "private-capability", "native-run", http)
            await client.request(
                AgentCallAction.START, {"target_id": "configured", "input": {"run_id": "business-data"}}
            )
            for field in ("capability", "run_id", "action"):
                with pytest.raises(AgentCallClientError, match="authority_override"):
                    await client.request(AgentCallAction.START, {field: "forged"})
            assert "private-capability" not in repr(client)
            assert "inner-secret" not in repr(client)
        assert len(requests) == 1
        assert str(requests[0].url) == "https://inner.example/inner/api/agent-call/runtime"
        assert requests[0].headers["X-Inner-Api-Key"] == "inner-secret"
        assert json.loads(requests[0].content) == {
            "target_id": "configured",
            "input": {"run_id": "business-data"},
            "run_id": "native-run",
            "capability": "private-capability",
            "action": "start",
        }

    asyncio.run(exercise())


def test_uncertain_post_is_not_retried_and_never_returns_a_peer_exception():
    async def exercise():
        requests = []

        def fail(request):
            requests.append(request)
            raise httpx.ReadTimeout("private-capability https://credential.invalid", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as http:
            client = AgentCallClient("https://inner.example", "key", "capability", "run", http)
            with pytest.raises(AgentCallClientError) as error:
                await client.request(AgentCallAction.START, {"input": "work"})
            assert error.value.uncertain
            assert str(error.value) == "agent_call_transport_unavailable"
            assert len(requests) == 1

    asyncio.run(exercise())


def test_error_body_and_protocol_failure_are_not_model_observations():
    async def exercise():
        replies = [
            httpx.Response(403, json={"code": "private capability value", "message": "private-capability"}),
            httpx.Response(200, text="private-capability"),
        ]
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: replies.pop(0))) as http:
            client = AgentCallClient("https://inner.example", "key", "capability", "run", http)
            for reason in ("agent_call_denied", "agent_call_protocol_error"):
                with pytest.raises(AgentCallClientError) as error:
                    await client.request(AgentCallAction.QUERY, {"call_id": "call"})
                assert str(error.value) == reason

    asyncio.run(exercise())


def test_tagged_actionable_message_is_not_a_terminal_and_config_errors_hide_capability():
    event = parse_delivery({"kind": "actionable", "call_id": "A", "sequence": 1, "payload": {"question": "SKU?"}})
    assert isinstance(event, ActionableDelivery)
    assert not hasattr(event, "delivery_token")
    with pytest.raises(AgentCallClientError, match="protocol_error"):
        parse_delivery({"kind": "terminal", "call_id": "A", "payload": {"question": "SKU?"}})
    with pytest.raises(ValidationError) as error:
        AgentCallLayerConfig.model_validate(
            {"capability": "private-capability", "url": "https://model-selected.invalid"}
        )
    assert "private-capability" not in str(error.value)


def test_prepared_candidate_supports_safe_card_inputs_and_skills_with_empty_legacy_defaults():
    candidate = {
        "target_id": "11111111-1111-1111-1111-111111111111",
        "target_kind": "dify",
        "name": "Delivery",
        "description": "Published capability",
        "version_id": "release",
    }
    legacy = AgentCallLayerConfig(capability="private", candidates=[candidate])
    assert legacy.candidates[0].inputs == legacy.candidates[0].skills == ()
    expanded = AgentCallLayerConfig.model_validate(
        {
            "capability": "private",
            "candidates": [
                {
                    **candidate,
                    "inputs": [{"name": "order", "type": "file", "required": True, "label": "Order"}],
                    "skills": [
                        {
                            "id": "delivery",
                            "name": "Check delivery",
                            "description": "Use PO",
                            "examples": ["Check PO-2048"],
                            "input_modes": ["text/plain"],
                            "output_modes": ["text/plain"],
                        }
                    ],
                }
            ],
        }
    )
    assert expanded.candidates[0].inputs[0].required
    assert expanded.candidates[0].skills[0].examples == ("Check PO-2048",)
