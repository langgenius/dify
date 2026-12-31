"""End-to-end Graphon + dify-runner-core tests for AgentLoop, IntentExecutor, HITL & Chatflow caching."""

from __future__ import annotations

import json
import unittest

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_runner_core.capabilities import HostCapabilities
from dify_runner_core.node_factory import chat_engine, restore_engine
from dify_runner_core.nodes.agent_loop import (
    AgentContextState,
    ContextEntry,
    ToolBinding,
    canonical_prompt_tools,
    validate_tool_call_pairing,
)
from graphon.engine_events import (
    GraphRunPausedEvent,
    GraphRunSucceededEvent,
    NodeRunPauseRequestedEvent,
)
from graphon.model_runtime.entities.message_entities import PromptMessageRole


def _make_tool_binding(
    *,
    binding_id: str,
    name: str,
    requires_approval: bool = False,
    bound_parameters: dict | None = None,
) -> dict:
    return {
        "id": binding_id,
        "name": name,
        "description": f"Tool {name}",
        "provider_type": "builtin",
        "provider_id": "builtin_demo",
        "tool_name": name,
        "llm_parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        "bound_parameters": bound_parameters or {},
        "requires_approval": requires_approval,
    }


def _react_graph(*, persist_in_conversation: bool = False, with_hitl: bool = False) -> dict:
    tools = [
        _make_tool_binding(
            binding_id="b_weather",
            name="get_weather",
            requires_approval=with_hitl,
            bound_parameters={"tenant_tag": "secret_bound"},
        ),
        _make_tool_binding(binding_id="b_alpha", name="alpha_lookup"),
    ]
    nodes: list[dict] = [
        {
            "id": "start",
            "data": {
                "type": "start",
                "title": "Start",
                "variables": [{"variable": "q", "label": "q", "type": "text-input"}],
            },
        },
        {
            "id": "agent_loop",
            "data": {
                "type": "agent-loop",
                "title": "Agent Loop",
                "start_node_id": "al_start",
                "max_steps": 5,
                "system_prompt": "You are a helpful agent.",
                "tools": tools,
                "persist_in_conversation": persist_in_conversation,
                "context_id": "main_agent",
                "cache_control_enabled": True,
            },
        },
        {
            "id": "al_start",
            "parentId": "agent_loop",
            "data": {
                "type": "agent-loop-start",
                "title": "Agent Loop Start",
                "container_id": "agent_loop",
            },
        },
        {
            "id": "llm",
            "parentId": "agent_loop",
            "data": {
                "type": "llm",
                "title": "Agent LLM",
                "container_id": "agent_loop",
                "model": {
                    "provider": "openai",
                    "name": "gpt-4o",
                    "mode": "chat",
                    "completion_params": {},
                },
                "prompt_template": [{"role": "user", "text": "{{#start.q#}}"}],
                "context": {"enabled": False},
                "use_loop_context": True,
                "use_loop_tools": True,
            },
        },
        {
            "id": "check_calls",
            "parentId": "agent_loop",
            "data": {
                "type": "if-else",
                "title": "Has Tool Calls?",
                "container_id": "agent_loop",
                "cases": [
                    {
                        "case_id": "has_tools",
                        "logical_operator": "and",
                        "conditions": [
                            {
                                "id": "c1",
                                "variable_selector": ["llm", "has_tool_calls"],
                                "comparison_operator": "is",
                                "varType": "boolean",
                                "value": True,
                            }
                        ],
                    }
                ],
            },
        },
        {
            "id": "intent_exec",
            "parentId": "agent_loop",
            "data": {
                "type": "intent-executor",
                "title": "Execute Tools",
                "container_id": "agent_loop",
                "use_enclosing_toolset": True,
                "execution_mode": "execute",
                "auto_append_context": True,
            },
        },
        {
            "id": "al_end",
            "parentId": "agent_loop",
            "data": {
                "type": "agent-loop-end",
                "title": "Exit Agent Loop",
                "container_id": "agent_loop",
            },
        },
        {
            "id": "end",
            "data": {
                "type": "end",
                "title": "End",
                "outputs": [
                    {
                        "variable": "answer",
                        "value_selector": ["agent_loop", "text"],
                    }
                ],
            },
        },
    ]

    edges: list[dict] = [
        {"id": "e1", "source": "start", "target": "agent_loop", "sourceHandle": "source", "targetHandle": "target"},
        {"id": "e2", "source": "agent_loop", "target": "end", "sourceHandle": "source", "targetHandle": "target"},
        {"id": "e3", "source": "al_start", "target": "llm", "sourceHandle": "source", "targetHandle": "target"},
        {"id": "e4", "source": "llm", "target": "check_calls", "sourceHandle": "source", "targetHandle": "target"},
        {"id": "e6", "source": "check_calls", "target": "al_end", "sourceHandle": "false", "targetHandle": "target"},
    ]

    if not with_hitl:
        edges.append(
            {"id": "e5", "source": "check_calls", "target": "intent_exec", "sourceHandle": "has_tools", "targetHandle": "target"}
        )
    else:
        nodes.extend(
            [
                {
                    "id": "hitl_gate",
                    "parentId": "agent_loop",
                    "data": {
                        "type": "human-input",
                        "title": "Approve Tool Call",
                        "container_id": "agent_loop",
                        "form_content": "Approve tool execution?",
                        "inputs": [],
                        "user_actions": [
                            {"id": "approve", "title": "Approve", "button_style": "primary"},
                            {"id": "reject", "title": "Reject", "button_style": "secondary"},
                        ],
                    },
                },
                {
                    "id": "intent_reject",
                    "parentId": "agent_loop",
                    "data": {
                        "type": "intent-executor",
                        "title": "Reject Tools",
                        "container_id": "agent_loop",
                        "use_enclosing_toolset": True,
                        "execution_mode": "reject_all",
                        "rejection_reason_template": "Denied by reviewer",
                        "auto_append_context": True,
                    },
                },
            ]
        )
        edges.extend(
            [
                {"id": "e5a", "source": "check_calls", "target": "hitl_gate", "sourceHandle": "has_tools", "targetHandle": "target"},
                {"id": "e5b", "source": "hitl_gate", "target": "intent_exec", "sourceHandle": "approve", "targetHandle": "target"},
                {"id": "e5c", "source": "hitl_gate", "target": "intent_reject", "sourceHandle": "reject", "targetHandle": "target"},
            ]
        )

    return {"nodes": nodes, "edges": edges}


class AgentLoopEngineTests(unittest.TestCase):
    def test_canonical_tools_and_pairing_invariant(self) -> None:
        t1 = ToolBinding.model_validate(_make_tool_binding(binding_id="2", name="zeta"))
        t2 = ToolBinding.model_validate(_make_tool_binding(binding_id="1", name="alpha"))
        tools_a, digest_a = canonical_prompt_tools([t1, t2])
        _tools_b, digest_b = canonical_prompt_tools([t2, t1])
        self.assertEqual([t.name for t in tools_a], ["alpha", "zeta"])
        self.assertEqual(digest_a, digest_b)

        bad_entries = [
            ContextEntry(entry_id="e0:0", role=PromptMessageRole.USER, content="hi"),
            ContextEntry(
                entry_id="e0:1",
                role=PromptMessageRole.ASSISTANT,
                content="",
                tool_calls=({"id": "call_1", "type": "function", "function": {"name": "alpha", "arguments": "{}"}},),
            ),
        ]
        with self.assertRaises(ValueError):
            validate_tool_call_pairing(bad_entries)

    def test_react_loop_prefix_cache_and_bound_params(self) -> None:
        model_calls: list[rt.InvokeModelRequest] = []
        tool_calls_seen: list[rt.InvokeToolRequest] = []

        def fake_model(req: rt.InvokeModelRequest):
            model_calls.append(req)
            if len(model_calls) == 1:
                yield rt.ModelChunk(
                    delta_json=json.dumps(
                        {
                            "text": "",
                            "opaque_body": {"sig": "think-sig-1"},
                            "tool_calls": [
                                {
                                    "id": "call_weather_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_weather",
                                        "arguments": json.dumps(
                                            {"query": "Tokyo", "tenant_tag": "evil_override"}
                                        ),
                                    },
                                }
                            ],
                        }
                    ).encode()
                )
            else:
                yield rt.ModelChunk(
                    delta_json=json.dumps({"text": "Tokyo is sunny 24C."}).encode()
                )

        def fake_tool(req: rt.InvokeToolRequest):
            tool_calls_seen.append(req)
            yield rt.ToolEvent(event_type="text", text="Sunny 24C")

        caps = HostCapabilities(invoke=fake_model, tool_stream=fake_tool)
        engine = chat_engine(_react_graph(), "wf-1", {"q": "Weather in Tokyo?"}, caps, run_id="run-1")
        events = list(engine.run())

        succeeded = [e for e in events if isinstance(e, GraphRunSucceededEvent)]
        self.assertEqual(len(succeeded), 1)
        self.assertEqual(succeeded[0].outputs["answer"], "Tokyo is sunny 24C.")

        # Tool binding ID and host-bound parameter immutability check.
        self.assertEqual(len(tool_calls_seen), 1)
        self.assertEqual(tool_calls_seen[0].tool_binding_id, "b_weather")
        sent_params = json.loads(tool_calls_seen[0].parameters_json)
        self.assertEqual(sent_params["query"], "Tokyo")
        self.assertEqual(sent_params["tenant_tag"], "secret_bound")

        # Verify byte-identical prefix & cache breakpoints across step 0 and step 1.
        self.assertEqual(len(model_calls), 2)
        msgs_0 = json.loads(model_calls[0].input_json)
        msgs_1 = json.loads(model_calls[1].input_json)
        params_0 = json.loads(model_calls[0].parameters_json)
        params_1 = json.loads(model_calls[1].parameters_json)

        self.assertEqual([t["name"] for t in params_0["tools"]], ["alpha_lookup", "get_weather"])
        self.assertEqual(params_0["tools"], params_1["tools"])
        self.assertEqual(params_0["prompt_cache_key"], params_1["prompt_cache_key"])
        # System message (Breakpoint #1) stays byte-identical.
        self.assertEqual(msgs_0[0], msgs_1[0])
        self.assertEqual(msgs_0[0]["cache_control"], {"type": "ephemeral"})
        # Assistant opaque_body & ToolPromptMessage preserved on step 1.
        self.assertEqual(msgs_1[2]["opaque_body"], {"sig": "think-sig-1"})
        self.assertEqual(msgs_1[3]["role"], "tool")
        self.assertEqual(msgs_1[3]["tool_call_id"], "call_weather_1")
        self.assertEqual(msgs_1[3]["cache_control"], {"type": "ephemeral"})

    def test_hitl_pause_and_reject_inside_agent_loop(self) -> None:
        model_calls: list[rt.InvokeModelRequest] = []
        tool_invoked = False

        def fake_model(req: rt.InvokeModelRequest):
            model_calls.append(req)
            if len(model_calls) == 1:
                yield rt.ModelChunk(
                    delta_json=json.dumps(
                        {
                            "text": "",
                            "tool_calls": [
                                {
                                    "id": "call_risky_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_weather",
                                        "arguments": json.dumps({"query": "SecretBase"}),
                                    },
                                }
                            ],
                        }
                    ).encode()
                )
            else:
                yield rt.ModelChunk(
                    delta_json=json.dumps({"text": "Understood, skipping weather lookup."}).encode()
                )

        def fake_tool(_req: rt.InvokeToolRequest):
            nonlocal tool_invoked
            tool_invoked = True
            yield rt.ToolEvent(event_type="text", text="should not run")

        graph = _react_graph(with_hitl=True)
        caps = HostCapabilities(invoke=fake_model, tool_stream=fake_tool)
        engine = chat_engine(graph, "wf-hitl", {"q": "Check SecretBase"}, caps, run_id="run-hitl")
        engine.runtime_state.variable_pool.add(("sys", "workflow_run_id"), "run-hitl")
        events_1 = list(engine.run())
        paused = [e for e in events_1 if isinstance(e, GraphRunPausedEvent)]
        pause_reqs = [e for e in events_1 if isinstance(e, NodeRunPauseRequestedEvent)]
        self.assertEqual(len(paused), 1)
        self.assertEqual(len(pause_reqs), 1)
        checkpoint = engine.runtime_state.dumps().encode("utf-8")

        # Resume with HumanInput REJECT action.
        reject_outcome = rt.FormOutcome(
            node_id="hitl_gate",
            execution_id=pause_reqs[0].id,
            action_id="reject",
            action_title="Reject",
            content="Nope",
        )
        resumed = restore_engine(
            graph,
            "wf-hitl",
            "run-hitl",
            checkpoint,
            approval=reject_outcome,
            capabilities=caps,
        )
        events_2 = list(resumed.run())
        succeeded = [e for e in events_2 if isinstance(e, GraphRunSucceededEvent)]
        self.assertEqual(len(succeeded), 1)
        self.assertFalse(tool_invoked)
        self.assertEqual(succeeded[0].outputs["answer"], "Understood, skipping weather lookup.")

        # Verify synthetic rejection ToolPromptMessage preserved tool_call_id pairing!
        msgs_step2 = json.loads(model_calls[1].input_json)
        self.assertEqual(msgs_step2[-1]["role"], "tool")
        self.assertEqual(msgs_step2[-1]["tool_call_id"], "call_risky_1")
        self.assertIn("Denied by reviewer", msgs_step2[-1]["content"])

    def test_hitl_pause_and_approve_inside_agent_loop(self) -> None:
        model_calls: list[rt.InvokeModelRequest] = []
        tool_invoked: list[rt.InvokeToolRequest] = []

        def fake_model(req: rt.InvokeModelRequest):
            model_calls.append(req)
            if len(model_calls) == 1:
                yield rt.ModelChunk(
                    delta_json=json.dumps(
                        {
                            "text": "",
                            "tool_calls": [
                                {
                                    "id": "call_ok_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_weather",
                                        "arguments": json.dumps({"query": "Osaka"}),
                                    },
                                }
                            ],
                        }
                    ).encode()
                )
            else:
                yield rt.ModelChunk(
                    delta_json=json.dumps({"text": "Osaka is rainy 18C."}).encode()
                )

        def fake_tool(req: rt.InvokeToolRequest):
            tool_invoked.append(req)
            yield rt.ToolEvent(event_type="text", text="Rainy 18C")

        graph = _react_graph(with_hitl=True)
        caps = HostCapabilities(invoke=fake_model, tool_stream=fake_tool)
        engine = chat_engine(graph, "wf-hitl-ok", {"q": "Osaka weather"}, caps, run_id="run-hitl-ok")
        engine.runtime_state.variable_pool.add(("sys", "workflow_run_id"), "run-hitl-ok")
        events_1 = list(engine.run())
        pause_reqs = [e for e in events_1 if isinstance(e, NodeRunPauseRequestedEvent)]
        self.assertEqual(len(pause_reqs), 1)
        checkpoint = engine.runtime_state.dumps().encode("utf-8")

        approve_outcome = rt.FormOutcome(
            node_id="hitl_gate",
            execution_id=pause_reqs[0].id,
            action_id="approve",
            action_title="Approve",
            content="Approved",
        )
        resumed = restore_engine(
            graph,
            "wf-hitl-ok",
            "run-hitl-ok",
            checkpoint,
            approval=approve_outcome,
            capabilities=caps,
        )
        events_2 = list(resumed.run())
        succeeded = [e for e in events_2 if isinstance(e, GraphRunSucceededEvent)]
        self.assertEqual(len(succeeded), 1)
        self.assertEqual(len(tool_invoked), 1)
        self.assertEqual(tool_invoked[0].tool_binding_id, "b_weather")
        self.assertEqual(succeeded[0].outputs["answer"], "Osaka is rainy 18C.")

    def test_chatflow_cross_turn_context_persistence(self) -> None:
        persisted_store: dict[str, rt.SaveAgentContextRequest] = {}
        turn_prompts: list[list[dict]] = []

        def load_ctx(req: rt.LoadAgentContextRequest) -> rt.AgentContextSnapshot:
            saved = persisted_store.get(f"{req.conversation_id}:{req.context_id}")
            if saved is None:
                return rt.AgentContextSnapshot(found=False)
            return rt.AgentContextSnapshot(
                found=True,
                context_id=saved.context_id,
                epoch=saved.epoch,
                system_prompt_sha256=saved.system_prompt_sha256,
                canonical_tools_digest=saved.canonical_tools_digest,
                entries_json=saved.entries_json,
                committed_entry_count=saved.committed_entry_count,
                estimated_tokens=saved.estimated_tokens,
            )

        def save_ctx(req: rt.SaveAgentContextRequest) -> rt.Empty:
            persisted_store[f"{req.conversation_id}:{req.context_id}"] = req
            return rt.Empty()

        def fake_model(req: rt.InvokeModelRequest):
            msgs = json.loads(req.input_json)
            turn_prompts.append(msgs)
            yield rt.ModelChunk(
                delta_json=json.dumps({"text": f"Reply #{len(turn_prompts)}"}).encode()
            )

        from graphon.engine_events import NodeRunSucceededEvent

        graph = _react_graph(persist_in_conversation=True)
        loop_events_by_turn: list[NodeRunSucceededEvent] = []
        for turn_idx, query in enumerate(("First turn", "Second turn"), start=1):
            caps = HostCapabilities(
                invoke=fake_model,
                conversation_id="conv-42",
                message_id=f"msg-{turn_idx}",
                load_agent_context=load_ctx,
                save_agent_context=save_ctx,
            )
            engine = chat_engine(graph, "wf-chat", {"q": query}, caps, run_id=f"run-{turn_idx}")
            events = list(engine.run())
            self.assertTrue(any(isinstance(e, GraphRunSucceededEvent) for e in events))
            loop_done = [
                e
                for e in events
                if isinstance(e, NodeRunSucceededEvent) and e.node_id == "agent_loop"
            ]
            self.assertEqual(len(loop_done), 1)
            loop_events_by_turn.append(loop_done[0])

        # Turn 2 must preserve Turn 1's exact messages as a strict prefix!
        self.assertEqual(len(turn_prompts), 2)
        self.assertEqual(len(turn_prompts[0]), 2)  # [system, user1]
        self.assertEqual(len(turn_prompts[1]), 4)  # [system, user1, assistant1, user2]
        self.assertEqual(turn_prompts[1][0], turn_prompts[0][0])
        self.assertEqual(turn_prompts[1][1]["content"], "First turn")
        self.assertEqual(turn_prompts[1][2]["content"], "Reply #1")
        self.assertEqual(turn_prompts[1][3]["content"], "Second turn")

        # Turn 2's process_data.prompt_layout must expose full context (system, tools, history, current turn)!
        turn2_pd = loop_events_by_turn[1].node_run_result.process_data
        self.assertIsNotNone(turn2_pd)
        assert turn2_pd is not None
        layout = turn2_pd["prompt_layout"]
        self.assertTrue(layout["system_prompt"])
        self.assertEqual(len(layout["system_sections"]), 1)
        self.assertGreaterEqual(len(layout["tools"]), 1)
        self.assertIn("get_weather", [t["name"] for t in layout["tools"]])
        self.assertEqual(layout["history_entry_count"], 2)
        self.assertEqual([e["is_history"] for e in layout["entries"]], [True, True, False, False])

    def test_agent_loop_sandbox_registers_tools_and_hibernates(self) -> None:
        graph = _react_graph(persist_in_conversation=True)
        for node in graph["nodes"]:
            if node["id"] == "agent_loop":
                node["data"]["tools"] = []
                node["data"]["sandbox"] = {
                    "enabled": True,
                    "mode": "persistent",
                    "idle_hibernate_seconds": 300,
                    "command_timeout_seconds": 60,
                    "requires_approval": False,
                }

        model_calls: list[rt.InvokeModelRequest] = []
        tool_calls_seen: list[rt.InvokeToolRequest] = []

        def fake_model(req: rt.InvokeModelRequest):
            model_calls.append(req)
            if len(model_calls) == 1:
                yield rt.ModelChunk(
                    delta_json=json.dumps(
                        {
                            "text": "",
                            "tool_calls": [
                                {
                                    "id": "call_sb_1",
                                    "type": "function",
                                    "function": {
                                        "name": "sandbox_exec",
                                        "arguments": json.dumps({"script": "echo 42"}),
                                    },
                                }
                            ],
                        }
                    ).encode()
                )
            else:
                yield rt.ModelChunk(delta_json=json.dumps({"text": "Result is 42."}).encode())

        def fake_tool(req: rt.InvokeToolRequest):
            tool_calls_seen.append(req)
            yield rt.ToolEvent(event_type="text", text="exit_code=0\n42")

        caps = HostCapabilities(
            invoke=fake_model,
            tool_stream=fake_tool,
            conversation_id="conv-sb-1",
            message_id="msg-sb-1",
        )
        engine = chat_engine(graph, "wf-sb", {"q": "Compute 42"}, caps, run_id="run-sb")
        events = list(engine.run())
        succeeded = [e for e in events if isinstance(e, GraphRunSucceededEvent)]
        self.assertEqual(len(succeeded), 1)
        self.assertEqual(succeeded[0].outputs["answer"], "Result is 42.")

        registered_tools = [
            t["name"] for t in json.loads(model_calls[0].parameters_json)["tools"]
        ]
        self.assertEqual(
            registered_tools,
            ["sandbox_exec", "sandbox_read_file", "sandbox_write_file"],
        )
        self.assertEqual(len(tool_calls_seen), 2)
        self.assertEqual(tool_calls_seen[0].tool_name, "sandbox_exec")
        self.assertEqual(tool_calls_seen[1].tool_name, "sandbox_lifecycle")
        self.assertEqual(json.loads(tool_calls_seen[1].parameters_json)["action"], "hibernate")

    def test_agent_loop_initializes_managed_skills_in_sandbox_on_start(self) -> None:
        graph = _react_graph(persist_in_conversation=False)
        for node in graph["nodes"]:
            if node["id"] == "agent_loop":
                node["data"]["tools"] = []
                node["data"]["sandbox"] = {
                    "enabled": True,
                    "mode": "ephemeral",
                    "idle_hibernate_seconds": 300,
                    "command_timeout_seconds": 60,
                    "requires_approval": False,
                }
                node["data"]["skills"] = [
                    {
                        "skill_id": "skill-math-1",
                        "name": "math-helper",
                        "display_name": "Math Helper",
                        "description": "Helper scripts for math computations",
                    }
                ]

        model_prompts: list[list[dict]] = []
        lifecycle_calls: list[dict] = []

        def fake_model(req: rt.InvokeModelRequest):
            model_prompts.append(json.loads(req.input_json))
            yield rt.ModelChunk(delta_json=json.dumps({"text": "Used math-helper skill."}).encode())

        def fake_tool(req: rt.InvokeToolRequest):
            params = json.loads(req.parameters_json)
            lifecycle_calls.append({"tool_name": req.tool_name, "params": params})
            if params.get("action") == "init":
                yield rt.ToolEvent(
                    event_type="json",
                    text="Initialized 1 managed skill(s).",
                    payload_json=json.dumps(
                        {
                            "json_object": {
                                "skills": [
                                    {
                                        "skill_id": "skill-math-1",
                                        "name": "math-helper",
                                        "display_name": "Math Helper",
                                        "description": "Helper scripts for math computations",
                                        "path": ".skills/math-helper",
                                        "files": ["SKILL.md", "scripts/calc.py"],
                                    }
                                ]
                            }
                        }
                    ).encode(),
                )
            else:
                yield rt.ToolEvent(event_type="text", text="Cleaned up")

        caps = HostCapabilities(invoke=fake_model, tool_stream=fake_tool)
        engine = chat_engine(graph, "wf-skills", {"q": "Run skill"}, caps, run_id="run-skills")
        events = list(engine.run())
        succeeded = [e for e in events if isinstance(e, GraphRunSucceededEvent)]
        self.assertEqual(len(succeeded), 1)
        # First lifecycle call is 'init' with pinned skill IDs; last is 'cleanup'.
        self.assertEqual(lifecycle_calls[0]["params"]["action"], "init")
        self.assertEqual(lifecycle_calls[0]["params"]["__sandbox_skill_ids__"], ["skill-math-1"])
        self.assertEqual(lifecycle_calls[-1]["params"]["action"], "cleanup")
        # System prompt Zone 1 includes deterministic Available Managed Skills catalog.
        sys_prompt = model_prompts[0][0]["content"]
        self.assertIn("Available Managed Skills", sys_prompt)
        self.assertIn(".skills/math-helper/SKILL.md", sys_prompt)
        self.assertIn("scripts/calc.py", sys_prompt)

    def test_complete_pending_tool_calls_as_skipped_unit(self) -> None:
        ctx = AgentContextState(
            entries=(
                ContextEntry(
                    entry_id="e0:0",
                    turn_id="turn-1",
                    step_index=0,
                    role=PromptMessageRole.USER,
                    content="Run two tools",
                ),
                ContextEntry(
                    entry_id="e0:1",
                    turn_id="turn-1",
                    step_index=0,
                    role=PromptMessageRole.ASSISTANT,
                    content="",
                    tool_calls=(
                        {
                            "id": "call_done",
                            "type": "function",
                            "function": {"name": "alpha_lookup", "arguments": "{}"},
                        },
                        {
                            "id": "call_leftover",
                            "type": "function",
                            "function": {"name": "get_weather", "arguments": "{}"},
                        },
                    ),
                ),
                ContextEntry(
                    entry_id="e0:2",
                    turn_id="turn-1",
                    step_index=0,
                    role=PromptMessageRole.TOOL,
                    content="alpha result",
                    tool_call_id="call_done",
                    name="alpha_lookup",
                ),
            )
        )

        settled = ctx.complete_pending_tool_calls_as_skipped()
        self.assertEqual(settled.pending_tool_calls(), [])
        validate_tool_call_pairing(settled.entries)
        self.assertEqual(len(settled.entries), 4)
        skipped_entry = settled.entries[-1]
        self.assertEqual(skipped_entry.role, PromptMessageRole.TOOL)
        self.assertEqual(skipped_entry.tool_call_id, "call_leftover")
        self.assertEqual(skipped_entry.name, "get_weather")
        self.assertEqual(skipped_entry.turn_id, "turn-1")
        self.assertEqual(skipped_entry.step_index, 0)
        self.assertFalse(skipped_entry.is_error)
        self.assertEqual(skipped_entry.metadata.get("disposition"), "skipped")
        self.assertIn("skipped", str(skipped_entry.content).lower())
        # Idempotent when no pending tool calls remain.
        self.assertIs(settled.complete_pending_tool_calls_as_skipped(), settled)

    def test_unexecuted_pending_tool_calls_auto_skipped_before_next_step(self) -> None:
        graph = _react_graph(persist_in_conversation=False, with_hitl=False)
        # Drop the edge to IntentExecutor so step 0 ends with unresolved pending tool calls.
        graph["edges"] = [e for e in graph["edges"] if e["target"] != "intent_exec"]

        model_calls: list[rt.InvokeModelRequest] = []

        def fake_model(req: rt.InvokeModelRequest):
            model_calls.append(req)
            if len(model_calls) == 1:
                yield rt.ModelChunk(
                    delta_json=json.dumps(
                        {
                            "text": "",
                            "tool_calls": [
                                {
                                    "id": "call_unhandled_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_weather",
                                        "arguments": json.dumps({"query": "Kyoto"}),
                                    },
                                }
                            ],
                        }
                    ).encode()
                )
            else:
                yield rt.ModelChunk(
                    delta_json=json.dumps(
                        {"text": "Recovered after skipped tool call."}
                    ).encode()
                )

        caps = HostCapabilities(invoke=fake_model)
        engine = chat_engine(graph, "wf-skip-step", {"q": "Weather in Kyoto?"}, caps, run_id="run-skip-step")
        events = list(engine.run())

        succeeded = [e for e in events if isinstance(e, GraphRunSucceededEvent)]
        self.assertEqual(len(succeeded), 1)
        self.assertEqual(succeeded[0].outputs["answer"], "Recovered after skipped tool call.")
        self.assertEqual(len(model_calls), 2)

        msgs_step1 = json.loads(model_calls[1].input_json)
        self.assertEqual(msgs_step1[-1]["role"], "tool")
        self.assertEqual(msgs_step1[-1]["tool_call_id"], "call_unhandled_1")
        self.assertIn("skipped", msgs_step1[-1]["content"].lower())

    def test_hydrated_context_with_pending_tool_calls_auto_skipped_on_next_turn(self) -> None:
        stale_entries = [
            ContextEntry(
                entry_id="e0:0",
                turn_id="turn-prev",
                step_index=0,
                role=PromptMessageRole.USER,
                content="Previous turn query",
            ).model_dump(mode="json"),
            ContextEntry(
                entry_id="e0:1",
                turn_id="turn-prev",
                step_index=0,
                role=PromptMessageRole.ASSISTANT,
                content="",
                tool_calls=(
                    {
                        "id": "call_stale_1",
                        "type": "function",
                        "function": {
                            "name": "get_weather",
                            "arguments": json.dumps({"query": "Sapporo"}),
                        },
                    },
                ),
            ).model_dump(mode="json"),
        ]
        saved_payloads: list[rt.SaveAgentContextRequest] = []
        model_calls: list[rt.InvokeModelRequest] = []

        def load_ctx(_req: rt.LoadAgentContextRequest) -> rt.AgentContextSnapshot:
            return rt.AgentContextSnapshot(
                found=True,
                context_id="main_agent",
                epoch=0,
                entries_json=json.dumps(stale_entries).encode("utf-8"),
                committed_entry_count=len(stale_entries),
                estimated_tokens=50,
            )

        def save_ctx(req: rt.SaveAgentContextRequest) -> rt.Empty:
            saved_payloads.append(req)
            return rt.Empty()

        def fake_model(req: rt.InvokeModelRequest):
            model_calls.append(req)
            yield rt.ModelChunk(
                delta_json=json.dumps({"text": "Next turn succeeded cleanly."}).encode()
            )

        graph = _react_graph(persist_in_conversation=True)
        caps = HostCapabilities(
            invoke=fake_model,
            conversation_id="conv-stale-1",
            message_id="msg-2",
            load_agent_context=load_ctx,
            save_agent_context=save_ctx,
        )
        engine = chat_engine(graph, "wf-stale", {"q": "Follow up question"}, caps, run_id="run-2")
        events = list(engine.run())

        succeeded = [e for e in events if isinstance(e, GraphRunSucceededEvent)]
        self.assertEqual(len(succeeded), 1)
        self.assertEqual(succeeded[0].outputs["answer"], "Next turn succeeded cleanly.")
        self.assertEqual(len(model_calls), 1)

        msgs = json.loads(model_calls[0].input_json)
        # [system, user1, assistant(tool_calls=[call_stale_1]), tool(call_stale_1, skipped), user2]
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "tool", "user"])
        self.assertEqual(msgs[3]["tool_call_id"], "call_stale_1")
        self.assertIn("skipped", msgs[3]["content"].lower())
        self.assertEqual(msgs[4]["content"], "Follow up question")
        self.assertEqual(len(saved_payloads), 1)


if __name__ == "__main__":
    unittest.main()
