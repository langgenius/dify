"""Unit tests for the Agent node's persisted tool-call replay."""

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from core.workflow.nodes.agent.tool_call_history import (
    ReplayTurn,
    ToolCallRecord,
    build_replayed_history_prompt_messages,
    build_turn_prompt_messages,
    load_replay_turns,
    parse_tool_call_rounds,
    trim_history_to_token_limit,
)
from enums.creator import CreatorUserRole
from graphon.model_runtime.entities import (
    AssistantPromptMessage,
    PromptMessage,
    ToolPromptMessage,
    UserPromptMessage,
)
from models.enums import ConversationFromSource
from models.model import App, AppMode, Conversation, Message
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionStatus,
    WorkflowNodeExecutionTriggeredFrom,
)
from tests.helpers.unit.core.model_fixtures import make_model_instance

_BASE_TIME = datetime(2026, 12, 11, 9, 0, 0)
_EXECUTION_TIME = datetime(2026, 12, 11, 9, 0, 0)


def _batched_outputs(*, tool_call_id: str = "call-1") -> dict[str, object]:
    """Persisted outputs in the batched ``data.output.tool_responses`` shape."""
    return {
        "text": "It is 09:48.",
        "json": [
            {
                "id": "round-1",
                "parent_id": None,
                "label": "ROUND 1",
                "status": "success",
                "data": {
                    "output": {
                        "tool_responses": [
                            {
                                "tool_call_id": tool_call_id,
                                "tool_call_name": "current_time",
                                "tool_call_input": {"format": "%Y-%m-%d %H:%M:%S", "timezone": "Asia/Shanghai"},
                                "tool_response": "2026-12-11 09:48:06",
                            }
                        ]
                    }
                },
            }
        ],
    }


def _render(messages: Sequence[PromptMessage]) -> list[str]:
    """Render messages as compact role markers so ordering assertions stay readable."""
    rendered: list[str] = []
    for message in messages:
        if isinstance(message, ToolPromptMessage):
            rendered.append(f"tool[{message.tool_call_id}]={message.content}")
        elif isinstance(message, AssistantPromptMessage) and message.tool_calls:
            rendered.append("assistant-tools[" + ",".join(call.id for call in message.tool_calls) + "]")
        elif isinstance(message, UserPromptMessage):
            rendered.append(f"user={message.content}")
        elif isinstance(message, AssistantPromptMessage):
            rendered.append(f"assistant={message.content}")
        else:
            rendered.append(message.role.value)
    return rendered


def _count_one_token_per_message(prompt_messages: list[PromptMessage]) -> int:
    """Count one token per message so budget assertions stay exact and offline."""
    return len(prompt_messages)


def _persist_conversation(session: Session) -> Conversation:
    app = App(
        id=str(uuid4()),
        tenant_id=str(uuid4()),
        name="Agent replay app",
        mode=AppMode.ADVANCED_CHAT,
        enable_site=False,
        enable_api=False,
    )
    conversation = Conversation(
        id=str(uuid4()),
        app_id=app.id,
        mode=AppMode.ADVANCED_CHAT,
        name="Agent replay conversation",
        override_model_configs="{}",
        _inputs={},
        from_source=ConversationFromSource.API,
    )
    session.add_all([app, conversation])
    session.commit()
    return conversation


def _persist_message(
    session: Session,
    conversation_id: str,
    *,
    query: str,
    answer: str,
    workflow_run_id: str | None,
    minutes_ago: int,
    parent_message_id: str | None = None,
) -> Message:
    message = Message(
        id=str(uuid4()),
        app_id="app-1",
        conversation_id=conversation_id,
        _inputs={},
        query=query,
        message={},
        parent_message_id=parent_message_id,
        message_unit_price=Decimal(0),
        answer=answer,
        answer_tokens=5,
        answer_unit_price=Decimal(0),
        currency="USD",
        from_source=ConversationFromSource.API,
        workflow_run_id=workflow_run_id,
    )
    message.created_at = _BASE_TIME - timedelta(minutes=minutes_ago)
    session.add(message)
    session.commit()
    return message


def _persist_execution(
    session: Session,
    *,
    workflow_run_id: str,
    outputs: Mapping[str, object] | str,
    node_id: str = "agent-1",
    node_type: str = "agent",
    status: WorkflowNodeExecutionStatus = WorkflowNodeExecutionStatus.SUCCEEDED,
    index: int = 1,
) -> WorkflowNodeExecutionModel:
    execution = WorkflowNodeExecutionModel(
        id=str(uuid4()),
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        index=index,
        node_id=node_id,
        node_type=node_type,
        title="Agent",
        status=status,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        workflow_run_id=workflow_run_id,
        outputs=outputs if isinstance(outputs, str) else json.dumps(outputs),
    )
    execution.created_at = _EXECUTION_TIME
    session.add(execution)
    session.commit()
    return execution


class TestParseToolCallRounds:
    def test_reads_batched_tool_responses_shape(self) -> None:
        rounds = parse_tool_call_rounds(json.dumps(_batched_outputs()))

        assert rounds == (
            (
                ToolCallRecord(
                    tool_call_id="call-1",
                    tool_name="current_time",
                    arguments='{"format": "%Y-%m-%d %H:%M:%S", "timezone": "Asia/Shanghai"}',
                    response="2026-12-11 09:48:06",
                ),
            ),
        )

    def test_reads_already_decoded_outputs(self) -> None:
        assert parse_tool_call_rounds(_batched_outputs()) == parse_tool_call_rounds(json.dumps(_batched_outputs()))

    def test_reads_nested_call_entries_with_provider_ids(self) -> None:
        """The trajectory normalizer's shape: ROUND children carry the provider call id."""
        outputs: dict[str, object] = {
            "json": [
                {
                    "id": "thought-1",
                    "parent_id": "round-1",
                    "label": "gpt Thought",
                    "data": {
                        "output": "",
                        "tool_input": [{"args": {}, "name": "current_time"}],
                        "tool_name": "current_time",
                    },
                },
                {
                    "id": "call-log-1",
                    "parent_id": "round-1",
                    "label": "CALL current_time",
                    "status": "success",
                    "data": {
                        "output": {
                            "tool_call_id": "call-provider-1",
                            "tool_call_input": {"format": "%H:%M", "timezone": "UTC"},
                            "tool_call_name": "current_time",
                            "tool_response": "2026-09-30 07:03:00",
                        }
                    },
                },
            ]
        }

        rounds = parse_tool_call_rounds(outputs)

        assert rounds == (
            (
                ToolCallRecord(
                    tool_call_id="call-provider-1",
                    tool_name="current_time",
                    arguments='{"format": "%H:%M", "timezone": "UTC"}',
                    response="2026-09-30 07:03:00",
                ),
            ),
        )

    def test_falls_back_to_log_entry_ids_when_provider_id_is_absent(self) -> None:
        """Legacy CALL entries persist no provider id; the log entry id keeps replay stable."""
        outputs: dict[str, object] = {
            "json": [
                {
                    "id": "tool-1",
                    "label": "CALL current_time",
                    "data": {
                        "tool_name": "current_time",
                        "tool_call_args": {"timezone": "Asia/Shanghai"},
                        "output": "18:00",
                    },
                },
                {
                    "id": "tool-2",
                    "label": "CALL weather",
                    "data": {
                        "output": {
                            "tool_call_name": "weather",
                            "tool_call_input": {"city": "Shanghai"},
                            "tool_response": "sunny",
                        }
                    },
                },
                {"data": []},
            ]
        }

        rounds = parse_tool_call_rounds(outputs)

        assert rounds == (
            (
                ToolCallRecord(
                    tool_call_id="tool-1",
                    tool_name="current_time",
                    arguments='{"timezone": "Asia/Shanghai"}',
                    response="18:00",
                ),
                ToolCallRecord(
                    tool_call_id="tool-2",
                    tool_name="weather",
                    arguments='{"city": "Shanghai"}',
                    response="sunny",
                ),
            ),
        )

    def test_ignores_thought_summaries_without_call_identity(self) -> None:
        outputs: dict[str, object] = {
            "json": [
                {
                    "id": "thought-1",
                    "parent_id": "round-1",
                    "label": "gpt Thought",
                    "data": {
                        "output": "",
                        "tool_name": "current_time",
                        "tool_input": [{"args": {}, "name": "current_time"}],
                    },
                }
            ]
        }

        assert parse_tool_call_rounds(outputs) == ()

    def test_drops_a_round_when_any_call_cannot_be_paired(self) -> None:
        """A call without an id cannot be answered by a tool message, so its round goes."""
        outputs: dict[str, object] = {
            "json": [
                {
                    "label": "ROUND 1",
                    "data": {
                        "output": {
                            "tool_responses": [
                                {"tool_call_id": "call-1", "tool_call_name": "current_time", "tool_response": "09:48"},
                                {"tool_call_name": "weather", "tool_response": "sunny"},
                            ]
                        }
                    },
                }
            ]
        }

        assert parse_tool_call_rounds(outputs) == ()

    @pytest.mark.parametrize(
        "outputs",
        [
            None,
            "",
            "not json",
            "[1, 2, 3]",
            {"json": "unexpected"},
            {"json": []},
        ],
    )
    def test_degrades_without_raising_on_unusable_outputs(self, outputs: str | Mapping[str, object] | None) -> None:
        assert parse_tool_call_rounds(outputs) == ()


class TestBuildTurnPromptMessages:
    def _turn(self) -> ReplayTurn:
        return ReplayTurn(
            query="what time is it?",
            answer="It is 2026-12-11 09:48:06 now.",
            rounds=parse_tool_call_rounds(_batched_outputs()),
        )

    def test_pairs_every_tool_call_with_its_result(self) -> None:
        messages = build_turn_prompt_messages(self._turn(), tool_result_max_chars=300)

        assert _render(messages) == [
            "user=what time is it?",
            "assistant-tools[call-1]",
            "tool[call-1]=2026-12-11 09:48:06",
            "assistant=It is 2026-12-11 09:48:06 now.",
        ]

    def test_truncates_tool_results_without_touching_call_arguments(self) -> None:
        messages = build_turn_prompt_messages(self._turn(), tool_result_max_chars=4)

        tool_message = messages[2]
        assistant_message = messages[1]
        assert isinstance(tool_message, ToolPromptMessage)
        assert tool_message.content == "2026\n...(truncated)"
        assert isinstance(assistant_message, AssistantPromptMessage)
        assert assistant_message.tool_calls[0].function.arguments == (
            '{"format": "%Y-%m-%d %H:%M:%S", "timezone": "Asia/Shanghai"}'
        )

    def test_omits_tool_rounds_when_replay_is_disabled(self) -> None:
        messages = build_turn_prompt_messages(self._turn(), tool_result_max_chars=0)

        assert _render(messages) == [
            "user=what time is it?",
            "assistant=It is 2026-12-11 09:48:06 now.",
        ]


class TestTrimHistoryToTokenLimit:
    @staticmethod
    def _groups() -> list[list[PromptMessage]]:
        return [
            [UserPromptMessage(content="q1"), AssistantPromptMessage(content="a1")],
            [UserPromptMessage(content="q2"), AssistantPromptMessage(content="a2")],
            [UserPromptMessage(content="q3"), AssistantPromptMessage(content="a3")],
        ]

    def test_keeps_every_turn_within_budget(self) -> None:
        messages = trim_history_to_token_limit(
            self._groups(),
            count_tokens=lambda prompt_messages: len(prompt_messages) * 100,
            max_token_limit=600,
        )

        assert [message.content for message in messages] == ["q1", "a1", "q2", "a2", "q3", "a3"]

    def test_drops_whole_turns_from_the_head(self) -> None:
        messages = trim_history_to_token_limit(
            self._groups(),
            count_tokens=lambda prompt_messages: len(prompt_messages) * 100,
            max_token_limit=400,
        )

        assert [message.content for message in messages] == ["q2", "a2", "q3", "a3"]

    def test_keeps_the_newest_turn_even_when_it_alone_exceeds_the_budget(self) -> None:
        messages = trim_history_to_token_limit(
            self._groups(),
            count_tokens=lambda prompt_messages: len(prompt_messages) * 100,
            max_token_limit=50,
        )

        assert messages == self._groups()[-1]

    def test_returns_empty_for_no_groups(self) -> None:
        groups: list[list[PromptMessage]] = []

        assert (
            trim_history_to_token_limit(
                groups,
                count_tokens=lambda prompt_messages: _count_one_token_per_message(prompt_messages),
                max_token_limit=2000,
            )
            == []
        )


class TestLoadReplayTurns:
    def test_attaches_rounds_to_the_matching_turn(self, sqlite_session: Session) -> None:
        conversation = _persist_conversation(sqlite_session)
        older = _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it?",
            answer="It is 09:48.",
            workflow_run_id="run-2",
            minutes_ago=2,
        )
        _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it? 2",
            answer="It is 09:49.",
            workflow_run_id="run-3",
            minutes_ago=1,
            parent_message_id=older.id,
        )
        _persist_execution(sqlite_session, workflow_run_id="run-2", outputs=_batched_outputs())

        turns = load_replay_turns(
            sqlite_session,
            conversation_id=conversation.id,
            message_limit=20,
            node_id="agent-1",
        )

        assert [turn.query for turn in turns] == ["what time is it?", "what time is it? 2"]
        assert turns[0].rounds == parse_tool_call_rounds(_batched_outputs())
        assert turns[1].rounds == ()

    def test_ignores_executions_of_other_nodes_and_failures(self, sqlite_session: Session) -> None:
        conversation = _persist_conversation(sqlite_session)
        _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it?",
            answer="It is 09:48.",
            workflow_run_id="run-2",
            minutes_ago=1,
        )
        _persist_execution(sqlite_session, workflow_run_id="run-2", outputs=_batched_outputs(), node_id="other-node")
        _persist_execution(
            sqlite_session,
            workflow_run_id="run-2",
            outputs=_batched_outputs(),
            status=WorkflowNodeExecutionStatus.FAILED,
        )

        turns = load_replay_turns(
            sqlite_session,
            conversation_id=conversation.id,
            message_limit=20,
            node_id="agent-1",
        )

        assert [turn.rounds for turn in turns] == [()]

    def test_uses_the_latest_execution_when_the_node_ran_repeatedly(self, sqlite_session: Session) -> None:
        conversation = _persist_conversation(sqlite_session)
        _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it?",
            answer="It is 09:49.",
            workflow_run_id="run-2",
            minutes_ago=1,
        )
        _persist_execution(
            sqlite_session,
            workflow_run_id="run-2",
            outputs=_batched_outputs(tool_call_id="call-earlier"),
            index=1,
        )
        _persist_execution(
            sqlite_session,
            workflow_run_id="run-2",
            outputs=_batched_outputs(tool_call_id="call-final"),
            index=2,
        )

        turns = load_replay_turns(
            sqlite_session,
            conversation_id=conversation.id,
            message_limit=20,
            node_id="agent-1",
        )

        assert turns[0].rounds[0][0].tool_call_id == "call-final"


class TestBuildReplayedHistoryPromptMessages:
    def test_replays_tool_calls_across_turns(self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        conversation = _persist_conversation(sqlite_session)
        older = _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it?",
            answer="It is 09:48.",
            workflow_run_id="run-2",
            minutes_ago=2,
        )
        _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it? 2",
            answer="It is 09:49.",
            workflow_run_id="run-3",
            minutes_ago=1,
            parent_message_id=older.id,
        )
        _persist_execution(sqlite_session, workflow_run_id="run-2", outputs=_batched_outputs(tool_call_id="call-1"))
        _persist_execution(sqlite_session, workflow_run_id="run-3", outputs=_batched_outputs(tool_call_id="call-2"))
        model_instance = make_model_instance(provider="openai", model="gpt-4o-mini")
        monkeypatch.setattr(model_instance, "get_llm_num_tokens", _count_one_token_per_message)

        messages = build_replayed_history_prompt_messages(
            conversation_id=conversation.id,
            model_instance=model_instance,
            message_limit=20,
            node_id="agent-1",
            tool_result_max_chars=300,
        )

        assert _render(messages) == [
            "user=what time is it?",
            "assistant-tools[call-1]",
            "tool[call-1]=2026-12-11 09:48:06",
            "assistant=It is 09:48.",
            "user=what time is it? 2",
            "assistant-tools[call-2]",
            "tool[call-2]=2026-12-11 09:48:06",
            "assistant=It is 09:49.",
        ]

    def test_keeps_tool_pairs_together_when_the_budget_trims_turns(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conversation = _persist_conversation(sqlite_session)
        older = _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it?",
            answer="It is 09:48.",
            workflow_run_id="run-2",
            minutes_ago=2,
        )
        _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it? 2",
            answer="It is 09:49.",
            workflow_run_id="run-3",
            minutes_ago=1,
            parent_message_id=older.id,
        )
        _persist_execution(sqlite_session, workflow_run_id="run-2", outputs=_batched_outputs(tool_call_id="call-1"))
        _persist_execution(sqlite_session, workflow_run_id="run-3", outputs=_batched_outputs(tool_call_id="call-2"))
        model_instance = make_model_instance(provider="openai", model="gpt-4o-mini")
        monkeypatch.setattr(model_instance, "get_llm_num_tokens", _count_one_token_per_message)

        messages = build_replayed_history_prompt_messages(
            conversation_id=conversation.id,
            model_instance=model_instance,
            message_limit=20,
            node_id="agent-1",
            tool_result_max_chars=300,
            max_token_limit=4,
        )

        assert _render(messages) == [
            "user=what time is it? 2",
            "assistant-tools[call-2]",
            "tool[call-2]=2026-12-11 09:48:06",
            "assistant=It is 09:49.",
        ]

    def test_replays_text_only_when_no_execution_records_exist(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conversation = _persist_conversation(sqlite_session)
        _persist_message(
            sqlite_session,
            conversation.id,
            query="what time is it?",
            answer="It is 09:48.",
            workflow_run_id="run-2",
            minutes_ago=1,
        )
        model_instance = make_model_instance(provider="openai", model="gpt-4o-mini")
        monkeypatch.setattr(model_instance, "get_llm_num_tokens", _count_one_token_per_message)

        messages = build_replayed_history_prompt_messages(
            conversation_id=conversation.id,
            model_instance=model_instance,
            message_limit=20,
            node_id="agent-1",
            tool_result_max_chars=300,
        )

        assert _render(messages) == ["user=what time is it?", "assistant=It is 09:48."]

    def test_returns_empty_for_an_empty_conversation(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conversation = _persist_conversation(sqlite_session)
        model_instance = make_model_instance(provider="openai", model="gpt-4o-mini")
        monkeypatch.setattr(model_instance, "get_llm_num_tokens", _count_one_token_per_message)

        messages = build_replayed_history_prompt_messages(
            conversation_id=conversation.id,
            model_instance=model_instance,
            message_limit=20,
            node_id="agent-1",
            tool_result_max_chars=300,
        )

        assert messages == []
