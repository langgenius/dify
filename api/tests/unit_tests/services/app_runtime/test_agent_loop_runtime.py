"""Unit tests for pure-workflow AgentLoop RuntimeHost contracts, SQL store, and node schemas."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models.agent_context import ConversationAgentContext
from repositories.app_runtime.agent_contexts import SQLAgentContextStore
from services.app_runtime import (
    ChatMessageRole,
    Message,
    Revision,
    Run,
    RunConflictError,
    RuntimePolicy,
    UnsupportedWorkflowError,
    intent_executor_tool_spec,
    published_dsl,
)
from services.workflow.node_schemas import get_node_type_classes_mapping


def _sample_agent_graph() -> str:
    graph = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "al_1",
                "data": {
                    "type": "agent-loop",
                    "title": "Agent Loop",
                    "start_node_id": "al_start",
                    "max_steps": 10,
                    "system_prompt": "Be helpful.",
                    "tools": [
                        {
                            "id": "bind_search",
                            "name": "web_search",
                            "description": "Search the web",
                            "provider_type": "builtin",
                            "provider_id": "google",
                            "tool_name": "google_search",
                            "llm_parameters": {
                                "type": "object",
                                "properties": {"query": {"type": "string"}},
                                "required": ["query"],
                            },
                            "bound_parameters": {"region": "jp"},
                            "requires_approval": True,
                        }
                    ],
                },
            },
            {
                "id": "al_start",
                "parentId": "al_1",
                "data": {"type": "agent-loop-start", "title": "Start", "container_id": "al_1"},
            },
            {
                "id": "llm_1",
                "parentId": "al_1",
                "data": {
                    "type": "llm",
                    "title": "LLM",
                    "container_id": "al_1",
                    "model": {"provider": "openai", "name": "gpt-4o", "mode": "chat", "completion_params": {}},
                    "prompt_template": [],
                    "context": {"enabled": False},
                    "use_loop_context": True,
                    "use_loop_tools": True,
                },
            },
            {
                "id": "exec_1",
                "parentId": "al_1",
                "data": {
                    "type": "intent-executor",
                    "title": "Execute Tools",
                    "container_id": "al_1",
                    "use_enclosing_toolset": True,
                    "execution_mode": "execute",
                },
            },
            {
                "id": "al_end",
                "parentId": "al_1",
                "data": {"type": "agent-loop-end", "title": "End", "container_id": "al_1"},
            },
            {"id": "end", "data": {"type": "end", "title": "End", "outputs": []}},
        ],
        "edges": [],
    }
    return json.dumps(graph)


def test_sql_agent_context_store_crud_and_epoch_fencing() -> None:
    engine = create_engine("sqlite:///:memory:")
    ConversationAgentContext.__table__.create(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    store = SQLAgentContextStore(sessions)

    run_t1 = Run(Revision("tenant-1", "app-1", "rev-1", 1), "run-1", "user-1")
    run_t2 = Run(Revision("tenant-2", "app-1", "rev-1", 1), "run-2", "user-2")

    assert store.load(run=run_t1, conversation_id="conv-1", context_id="default") is None

    store.save(
        run=run_t1,
        conversation_id="conv-1",
        context_id="default",
        epoch=0,
        expected_epoch=0,
        system_prompt_sha256="sys-sha",
        canonical_tools_digest="tools-sha",
        entries_json=b'[{"entry_id":"e0:0","role":"user","content":"hello"}]',
        committed_entry_count=1,
        estimated_tokens=12,
        message_id="msg-1",
    )

    loaded = store.load(run=run_t1, conversation_id="conv-1", context_id="default")
    assert loaded is not None
    assert loaded.epoch == 0
    assert loaded.committed_entry_count == 1
    assert loaded.canonical_tools_digest == "tools-sha"

    # Cross-tenant isolation check.
    assert store.load(run=run_t2, conversation_id="conv-1", context_id="default") is None

    # Advance epoch on compaction.
    store.save(
        run=run_t1,
        conversation_id="conv-1",
        context_id="default",
        epoch=1,
        expected_epoch=0,
        system_prompt_sha256="sys-sha",
        canonical_tools_digest="tools-sha",
        entries_json=b'[{"entry_id":"e1:0","role":"user","content":"summary"}]',
        committed_entry_count=1,
        estimated_tokens=8,
        message_id="msg-2",
    )
    loaded_v2 = store.load(run=run_t1, conversation_id="conv-1", context_id="default")
    assert loaded_v2 is not None
    assert loaded_v2.epoch == 1

    # Stale expected_epoch must fail with RunConflictError.
    with pytest.raises(RunConflictError):
        store.save(
            run=run_t1,
            conversation_id="conv-1",
            context_id="default",
            epoch=1,
            expected_epoch=0,
            system_prompt_sha256="sys-sha",
            canonical_tools_digest="tools-sha",
            entries_json=b"[]",
            committed_entry_count=0,
            estimated_tokens=0,
        )


def test_intent_executor_tool_spec_resolves_pinned_enclosing_binding() -> None:
    graph = _sample_agent_graph()
    spec, bound = intent_executor_tool_spec(graph, "exec_1", "bind_search", "app-1")
    assert spec.provider_type == "builtin"
    assert spec.provider_id == "google"
    assert spec.tool_name == "google_search"
    assert spec.allow_dynamic_params is True
    assert bound == {"region": "jp"}

    with pytest.raises(UnsupportedWorkflowError):
        intent_executor_tool_spec(graph, "exec_1", "unregistered_tool", "app-1")


def test_published_dsl_admits_agent_loop_and_intent_executor() -> None:
    graph = _sample_agent_graph()
    policy = RuntimePolicy(allow_tools=True)
    exported = json.loads(published_dsl(graph, policy=policy))
    types = {n["data"]["type"] for n in exported["graph"]["nodes"]}
    assert {"agent-loop", "agent-loop-start", "agent-loop-end", "intent-executor", "llm"} <= types


def test_message_contract_accepts_tool_calls_tool_results_and_cache_control() -> None:
    assistant = Message.model_validate(
        {
            "role": ChatMessageRole.ASSISTANT,
            "content": "",
            "tool_calls": [{"id": "tc_1", "type": "function", "function": {"name": "web_search", "arguments": "{}"}}],
            "opaque_body": {"thinking_sig": "abc"},
        }
    )
    assert assistant.opaque_body == {"thinking_sig": "abc"}

    tool_msg = Message.model_validate(
        {
            "role": ChatMessageRole.TOOL,
            "content": "result",
            "tool_call_id": "tc_1",
            "name": "web_search",
            "cache_control": {"type": "ephemeral"},
        }
    )
    assert tool_msg.tool_call_id == "tc_1"
    assert tool_msg.cache_control == {"type": "ephemeral"}


def test_authoring_catalog_registers_agent_loop_and_intent_executor() -> None:
    catalog = get_node_type_classes_mapping()
    for node_type in ("agent-loop", "agent-loop-start", "agent-loop-end", "intent-executor"):
        assert node_type in catalog


def test_sandbox_tool_bindings_and_hibernation_state_persistence() -> None:
    engine = create_engine("sqlite:///:memory:")
    ConversationAgentContext.__table__.create(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    store = SQLAgentContextStore(sessions)
    run = Run(Revision("tenant-1", "app-1", "rev-1", 1), "run-sb", "user-1")

    assert store.load_sandbox_state(run=run, conversation_id="conv-sb", context_id="default") is None
    store.save_sandbox_state(
        run=run,
        conversation_id="conv-sb",
        context_id="default",
        sandbox_state_key="agent-loop-sandbox/tenant-1/conv-sb/default.tar.gz",
        sandbox_status="hibernated",
    )
    sb_state = store.load_sandbox_state(run=run, conversation_id="conv-sb", context_id="default")
    assert sb_state is not None
    assert sb_state.sandbox_status == "hibernated"
    assert sb_state.sandbox_state_key == "agent-loop-sandbox/tenant-1/conv-sb/default.tar.gz"

    graph_dict = json.loads(_sample_agent_graph())
    for node in graph_dict["nodes"]:
        if node["id"] == "al_1":
            node["data"]["sandbox"] = {
                "enabled": True,
                "mode": "persistent",
                "idle_hibernate_seconds": 300,
                "command_timeout_seconds": 60,
                "requires_approval": False,
            }
    sb_graph = json.dumps(graph_dict)
    exec_spec, bound = intent_executor_tool_spec(sb_graph, "exec_1", "sandbox_exec", "app-1")
    assert exec_spec.provider_type == "sandbox"
    assert exec_spec.tool_name == "sandbox_exec"
    assert bound["__sandbox_mode__"] == "persistent"

    lifecycle_spec, lc_bound = intent_executor_tool_spec(sb_graph, "al_1", "sandbox_lifecycle", "app-1")
    assert lifecycle_spec.provider_type == "sandbox"
    assert lifecycle_spec.tool_name == "sandbox_lifecycle"
    assert lc_bound["__sandbox_mode__"] == "persistent"
    assert lc_bound["__sandbox_skill_ids__"] == []

    # Verify pinned managed skills are extracted into host-bound __sandbox_skill_ids__.
    for node in graph_dict["nodes"]:
        if node["id"] == "al_1":
            node["data"]["skills"] = [{"skill_id": "sk-123", "name": "csv-analyzer"}]
    _, lc_bound_with_skills = intent_executor_tool_spec(
        json.dumps(graph_dict), "al_1", "sandbox_lifecycle", "app-1"
    )
    assert lc_bound_with_skills["__sandbox_skill_ids__"] == ["sk-123"]
