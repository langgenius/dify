import json
from collections.abc import Generator, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import core.app.apps.advanced_chat.app_runner as module
from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.apps.advanced_chat import app_runner as app_runner_module
from core.app.apps.advanced_chat.app_runner import AdvancedChatAppRunner
from core.app.entities.app_invoke_entities import AdvancedChatAppGenerateEntity, InvokeFrom
from core.app.entities.queue_entities import QueueAnnotationReplyEvent, QueueStopEvent
from core.moderation.base import ModerationError
from factories import variable_factory
from graphon.variables import SegmentType, VariableBase
from models import App as _app_runner_conversation_variables_App
from models import Conversation as _app_runner_conversation_variables_Conversation
from models import ConversationVariable
from models import Message as _app_runner_conversation_variables_Message
from models.model import App as _app_runner_input_moderation_App
from models.model import AppMode, IconType, MessageAnnotation
from models.model import Conversation as _app_runner_input_moderation_Conversation
from models.model import Message as _app_runner_input_moderation_Message
from models.workflow import Workflow, WorkflowType

"""SQLite-backed conversation-variable synchronization tests for AdvancedChatAppRunner."""


APP_ID = "11111111-1111-1111-1111-111111111111"
CONVERSATION_ID = "22222222-2222-2222-2222-222222222222"
OTHER_CONVERSATION_ID = "22222222-2222-2222-2222-222222222223"
VAR_1_ID = "33333333-3333-3333-3333-333333333333"
VAR_2_ID = "33333333-3333-3333-3333-333333333334"


def _variable(
    variable_id: str, name: str, value: str | int | float, value_type: SegmentType = SegmentType.STRING
) -> VariableBase:
    return variable_factory.build_conversation_variable_from_mapping(
        {
            "id": variable_id,
            "name": name,
            "value_type": value_type,
            "value": value,
        }
    )


def _runner(workflow_variables: Sequence[VariableBase]) -> AdvancedChatAppRunner:
    workflow = Workflow(
        id="55555555-5555-5555-5555-555555555555",
        tenant_id="66666666-6666-6666-6666-666666666666",
        app_id=APP_ID,
        type=WorkflowType.CHAT,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        _features="{}",
        created_by="44444444-4444-4444-4444-444444444444",
    )
    workflow.conversation_variables = workflow_variables
    conversation = _app_runner_conversation_variables_Conversation(id=CONVERSATION_ID, app_id=APP_ID)
    return AdvancedChatAppRunner(
        application_generate_entity=MagicMock(),
        queue_manager=MagicMock(),
        conversation=conversation,
        message=_app_runner_conversation_variables_Message(id="77777777-7777-7777-7777-777777777777"),
        dialogue_count=1,
        variable_loader=MagicMock(),
        workflow=workflow,
        system_user_id="44444444-4444-4444-4444-444444444444",
        app=_app_runner_conversation_variables_App(id=APP_ID, tenant_id=workflow.tenant_id),
    )


def _bind_runner_sessions(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    engine = sqlite_session.get_bind()
    monkeypatch.setattr(
        app_runner_module,
        "create_session",
        lambda: Session(engine, expire_on_commit=False),
    )


def _persist_variable(session: Session, *, variable: VariableBase, conversation_id: str = CONVERSATION_ID) -> None:
    session.add(
        ConversationVariable.from_variable(
            app_id=APP_ID,
            conversation_id=conversation_id,
            variable=variable,
        )
    )
    session.commit()


class TestAppRunnerConversationVariablesCases:
    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_missing_conversation_variables_are_added(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
        existing_variable = _variable(VAR_1_ID, "existing_var", "default1")
        new_variable = _variable(VAR_2_ID, "new_var", "default2")
        _persist_variable(sqlite_session, variable=existing_variable)
        _persist_variable(sqlite_session, variable=new_variable, conversation_id=OTHER_CONVERSATION_ID)
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner([existing_variable, new_variable])._initialize_conversation_variables()

        assert [variable.id for variable in variables] == [VAR_1_ID, VAR_2_ID]
        persisted = sqlite_session.scalars(
            select(ConversationVariable)
            .where(ConversationVariable.conversation_id == CONVERSATION_ID)
            .order_by(ConversationVariable.id)
        ).all()
        assert [variable.id for variable in persisted] == [VAR_1_ID, VAR_2_ID]

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_no_variables_creates_all(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
        workflow_variables = [
            _variable(VAR_1_ID, "var1", "default1"),
            _variable(VAR_2_ID, "var2", "default2"),
        ]
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner(workflow_variables)._initialize_conversation_variables()

        assert [variable.id for variable in variables] == [VAR_1_ID, VAR_2_ID]
        persisted = sqlite_session.scalars(select(ConversationVariable).order_by(ConversationVariable.id)).all()
        assert [variable.id for variable in persisted] == [VAR_1_ID, VAR_2_ID]

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_all_variables_exist_no_changes(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
        workflow_variables = [
            _variable(VAR_1_ID, "var1", "default1"),
            _variable(VAR_2_ID, "var2", "default2"),
        ]
        for variable in workflow_variables:
            _persist_variable(sqlite_session, variable=variable)
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner(workflow_variables)._initialize_conversation_variables()

        assert [variable.id for variable in variables] == [VAR_1_ID, VAR_2_ID]
        persisted = sqlite_session.scalars(select(ConversationVariable)).all()
        assert len(persisted) == 2

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_renamed_conversation_variable_keeps_value(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        stored_variable = _variable(VAR_1_ID, "customer_name", "Alice")
        renamed_variable = _variable(VAR_1_ID, "client_name", "")
        _persist_variable(sqlite_session, variable=stored_variable)
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner([renamed_variable])._initialize_conversation_variables()

        assert [variable.id for variable in variables] == [VAR_1_ID]
        assert variables[0].name == "client_name"
        assert list(variables[0].selector) == ["conversation", "client_name"]
        assert variables[0].value == "Alice"
        persisted = sqlite_session.scalars(
            select(ConversationVariable).where(ConversationVariable.conversation_id == CONVERSATION_ID)
        ).all()
        assert len(persisted) == 1
        assert persisted[0].id == VAR_1_ID
        assert persisted[0].to_variable().name == "client_name"
        assert persisted[0].to_variable().value == "Alice"

    @staticmethod
    @pytest.mark.parametrize("published_name", ["customer_name", "client_name"])
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_type_changed_conversation_variable_resets_to_default(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session, published_name: str
    ) -> None:
        stored_variable = _variable(VAR_1_ID, "customer_name", "Alice")
        changed_variable = _variable(VAR_1_ID, published_name, 0, SegmentType.NUMBER)
        _persist_variable(sqlite_session, variable=stored_variable)
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner([changed_variable])._initialize_conversation_variables()

        assert [variable.id for variable in variables] == [VAR_1_ID]
        assert variables[0].name == published_name
        assert variables[0].value_type == SegmentType.INTEGER
        assert variables[0].value == 0
        persisted = sqlite_session.scalars(
            select(ConversationVariable).where(ConversationVariable.conversation_id == CONVERSATION_ID)
        ).all()
        assert len(persisted) == 1
        assert persisted[0].to_variable().value == 0

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_renamed_non_uuid_conversation_variable_keeps_value(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        author_id = "opt-comp-prompt-var"
        stored_variable = _variable(author_id, "customer_name", "Alice")
        renamed_variable = _variable(author_id, "client_name", "")
        _persist_variable(sqlite_session, variable=stored_variable)
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner([renamed_variable])._initialize_conversation_variables()

        assert [variable.id for variable in variables] == [author_id]
        assert variables[0].name == "client_name"
        assert list(variables[0].selector) == ["conversation", "client_name"]
        assert variables[0].value == "Alice"
        persisted = sqlite_session.scalars(
            select(ConversationVariable).where(ConversationVariable.conversation_id == CONVERSATION_ID)
        ).all()
        assert len(persisted) == 1
        assert persisted[0].id == ConversationVariable.storage_id(renamed_variable)
        assert persisted[0].to_variable().value == "Alice"

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_rename_after_a_turn_on_the_old_code_keeps_working(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        author_id = "customer-name-var"
        # Turn before the rename: row under uuid5("customer_name").
        _persist_variable(sqlite_session, variable=_variable(author_id, "customer_name", "Alice"))
        # One turn after the rename on the old code: default row inserted
        # under uuid5("client_name") next to the stale row.
        _persist_variable(sqlite_session, variable=_variable(author_id, "client_name", ""))
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner([_variable(author_id, "client_name", "")])._initialize_conversation_variables()

        assert [variable.name for variable in variables] == ["client_name"]
        assert variables[0].value == "Alice"
        persisted = sqlite_session.scalars(
            select(ConversationVariable).where(ConversationVariable.conversation_id == CONVERSATION_ID)
        ).all()
        assert len(persisted) == 1
        assert persisted[0].id == ConversationVariable.storage_id(_variable(author_id, "client_name", ""))
        assert persisted[0].to_variable().value == "Alice"

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_rename_after_a_turn_on_the_old_code_keeps_changed_value(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        author_id = "customer-name-var"
        # Turn before the rename: row under uuid5("customer_name").
        _persist_variable(sqlite_session, variable=_variable(author_id, "customer_name", "Alice"))
        # One turn after the rename on the old code inserted a default row,
        # which the user has since changed to a non-default value.
        _persist_variable(sqlite_session, variable=_variable(author_id, "client_name", "Bob"))
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner([_variable(author_id, "client_name", "")])._initialize_conversation_variables()

        assert [variable.name for variable in variables] == ["client_name"]
        assert variables[0].value == "Bob"
        persisted = sqlite_session.scalars(
            select(ConversationVariable).where(ConversationVariable.conversation_id == CONVERSATION_ID)
        ).all()
        assert len(persisted) == 1
        assert persisted[0].to_variable().value == "Bob"

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_removed_conversation_variable_is_left_alone(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        removed_variable = _variable(VAR_1_ID, "old_var", "kept")
        kept_variable = _variable(VAR_2_ID, "new_var", "default2")
        _persist_variable(sqlite_session, variable=removed_variable)
        _bind_runner_sessions(monkeypatch, sqlite_session)

        variables = _runner([kept_variable])._initialize_conversation_variables()

        assert sorted(variable.name for variable in variables) == ["new_var", "old_var"]
        persisted = sqlite_session.scalars(
            select(ConversationVariable).where(ConversationVariable.conversation_id == CONVERSATION_ID)
        ).all()
        assert len(persisted) == 2

    @staticmethod
    def test_published_variable_for_row_rejects_unparsable_payload() -> None:
        row = ConversationVariable(
            id=VAR_1_ID,
            app_id=APP_ID,
            conversation_id=CONVERSATION_ID,
            data="not json",
        )
        assert AdvancedChatAppRunner._published_variable_for_row(row, {}) is None

    @staticmethod
    def test_published_variable_for_row_rejects_non_string_author_id() -> None:
        published = _variable(VAR_1_ID, "weird", "")
        by_author_id = {VAR_1_ID: published, "7": published}
        valid_row = ConversationVariable(
            id=VAR_1_ID,
            app_id=APP_ID,
            conversation_id=CONVERSATION_ID,
            data=published.model_dump_json(),
        )
        assert AdvancedChatAppRunner._published_variable_for_row(valid_row, by_author_id) is published
        for author_id in ("7", '["weird"]'):
            row = ConversationVariable(
                id=VAR_1_ID,
                app_id=APP_ID,
                conversation_id=CONVERSATION_ID,
                data=f'{{"id": {author_id}, "name": "weird", "value_type": "string", "value": "x"}}',
            )
            assert AdvancedChatAppRunner._published_variable_for_row(row, by_author_id) is None

    @staticmethod
    def test_holds_published_default_rejects_unparsable_payload() -> None:
        row = ConversationVariable(
            id=VAR_1_ID,
            app_id=APP_ID,
            conversation_id=CONVERSATION_ID,
            data="not json",
        )
        assert AdvancedChatAppRunner._holds_published_default(row, _variable(VAR_1_ID, "x", "")) is False

    @staticmethod
    @pytest.mark.parametrize("sqlite_session", [(ConversationVariable,)], indirect=True)
    def test_non_uuid_conversation_variable_is_created_once(
        monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
    ) -> None:
        author_id = "opt-comp-prompt-var"
        variable = _variable(author_id, "optimization_comparison_prompt", "-")
        _bind_runner_sessions(monkeypatch, sqlite_session)
        runner = _runner([variable])

        first = runner._initialize_conversation_variables()
        second = runner._initialize_conversation_variables()

        expected_row_id = ConversationVariable.storage_id(variable)
        assert variable.id == author_id
        assert [item.id for item in first] == [author_id]
        assert [item.id for item in second] == [author_id]
        persisted = sqlite_session.scalars(select(ConversationVariable)).all()
        assert [row.id for row in persisted] == [expected_row_id]
        assert persisted[0].to_variable().id == author_id


MINIMAL_GRAPH: dict[str, object] = {
    "nodes": [
        {
            "id": "start",
            "data": {
                "type": "start",
                "title": "Start",
            },
        }
    ],
    "edges": [],
}


def _patch_common_run_deps(runner: AdvancedChatAppRunner) -> AbstractContextManager[None]:
    """Context manager that patches common heavy deps used by run()."""
    return patch.multiple(
        "core.app.apps.advanced_chat.app_runner",
        RedisChannel=MagicMock(),
        redis_client=MagicMock(),
        WorkflowEntry=MagicMock(**{"return_value.run.return_value": iter([])}),
        RuntimeState=MagicMock(),
    )


class TestAppRunnerInputModerationCases:
    @staticmethod
    @pytest.fixture
    def build_runner(sqlite_session: Session) -> AdvancedChatAppRunner:
        """Construct a minimal AdvancedChatAppRunner with heavy dependencies mocked."""
        app_id = str(uuid4())
        workflow_id = str(uuid4())
        tenant_id = str(uuid4())

        # Mocks for constructor args
        mock_queue_manager = MagicMock()

        conversation = _app_runner_input_moderation_Conversation(id=str(uuid4()), app_id=app_id)
        message = _app_runner_input_moderation_Message(id=str(uuid4()), app_id=app_id, conversation_id=conversation.id)
        workflow = Workflow(
            id=workflow_id,
            tenant_id=tenant_id,
            app_id=app_id,
            type=WorkflowType.CHAT,
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(MINIMAL_GRAPH),
            _features="{}",
            created_by=str(uuid4()),
        )

        app_config = WorkflowUIBasedAppConfig(
            app_id=app_id, workflow_id=workflow_id, tenant_id=tenant_id, app_mode=AppMode.ADVANCED_CHAT
        )

        app = _app_runner_input_moderation_App(
            id=app_id,
            tenant_id=tenant_id,
            name="Advanced chat app",
            mode=AppMode.ADVANCED_CHAT,
            icon_type=IconType.EMOJI,
            icon="chat",
            icon_background="#ffffff",
            enable_site=False,
            enable_api=False,
        )
        sqlite_session.add(app)
        sqlite_session.commit()

        gen = AdvancedChatAppGenerateEntity(
            app_config=app_config,
            inputs={"q": "raw"},
            query="raw-query",
            files=[],
            user_id=str(uuid4()),
            invoke_from=InvokeFrom.SERVICE_API,
            workflow_run_id=str(uuid4()),
            task_id=str(uuid4()),
            stream=True,
        )

        runner = AdvancedChatAppRunner(
            application_generate_entity=gen,
            queue_manager=mock_queue_manager,
            conversation=conversation,
            message=message,
            dialogue_count=1,
            variable_loader=MagicMock(),
            workflow=workflow,
            system_user_id=str(uuid4()),
            app=app,
        )

        return runner

    @staticmethod
    def test_handle_input_moderation_stops_on_moderation_error(build_runner: AdvancedChatAppRunner) -> None:
        runner = build_runner

        # moderation_for_inputs raises ModerationError -> should stop and emit stop event
        with (
            patch.object(runner, "moderation_for_inputs", side_effect=ModerationError("blocked")),
            patch.object(runner, "_complete_with_stream_output") as mock_complete,
        ):
            stop, new_inputs, new_query = runner.handle_input_moderation(
                app_record=runner._app,
                app_generate_entity=runner.application_generate_entity,
                inputs={"k": "v"},
                query="hello",
                message_id="mid",
            )

            assert stop is True
            # inputs/query should be unchanged on error path
            assert new_inputs == {"k": "v"}
            assert new_query == "hello"
            # ensure stopped_by reason is INPUT_MODERATION
            assert mock_complete.called
            args, kwargs = mock_complete.call_args
            assert kwargs.get("stopped_by") == QueueStopEvent.StopBy.INPUT_MODERATION

    @staticmethod
    def test_run_applies_overridden_inputs_and_query_from_moderation(build_runner: AdvancedChatAppRunner) -> None:
        runner = build_runner
        runner.application_generate_entity.call_depth = 5

        overridden_inputs = {"q": "sanitized"}
        overridden_query = "sanitized-query"

        with (
            _patch_common_run_deps(runner),
            patch.object(
                runner,
                "moderation_for_inputs",
                return_value=(True, overridden_inputs, overridden_query),
            ) as mock_moderate,
            patch.object(runner, "handle_annotation_reply", return_value=False) as mock_anno,
            patch.object(runner, "_init_graph", return_value=MagicMock()) as mock_init_graph,
        ):
            runner.prepare()

            # moderation called with original values
            mock_moderate.assert_called_once()

            # application_generate_entity should be updated to overridden values
            assert runner.application_generate_entity.inputs == overridden_inputs
            assert runner.application_generate_entity.query == overridden_query

            # annotation reply should use the new query
            mock_anno.assert_called()
            assert mock_anno.call_args.kwargs.get("query") == overridden_query

            # since not stopped, graph initialization should proceed
            assert mock_init_graph.called
            assert mock_init_graph.call_args.kwargs["call_depth"] == 5

    @staticmethod
    def test_run_returns_early_when_direct_output_via_handle_input_moderation(
        build_runner: AdvancedChatAppRunner,
    ) -> None:
        runner = build_runner

        with (
            _patch_common_run_deps(runner),
            # Simulate handle_input_moderation signalling to stop
            patch.object(
                runner,
                "handle_input_moderation",
                return_value=(
                    True,
                    runner.application_generate_entity.inputs,
                    runner.application_generate_entity.query,
                ),
            ) as mock_handle,
            patch.object(runner, "_init_graph") as mock_init_graph,
            patch.object(runner, "handle_annotation_reply") as mock_anno,
        ):
            runner.prepare()

            mock_handle.assert_called_once()
            # Ensure no further steps executed
            mock_anno.assert_not_called()
            mock_init_graph.assert_not_called()

    @staticmethod
    def test_run_publishes_annotation_after_commit(build_runner: AdvancedChatAppRunner, sqlite_engine: Engine) -> None:
        runner = build_runner
        events: list[str] = []

        def record_commit(session: Session) -> None:
            if session.get_bind() is sqlite_engine:
                events.append("commit")

        event.listen(Session, "after_commit", record_commit)
        annotation_reply = MessageAnnotation(
            app_id=runner._app.id,
            question="question",
            content="annotated answer",
            account_id=str(uuid4()),
        )

        def publish(event: object) -> None:
            if isinstance(event, QueueAnnotationReplyEvent):
                events.append("publish")

        with (
            _patch_common_run_deps(runner),
            patch.object(
                runner,
                "handle_input_moderation",
                return_value=(
                    False,
                    runner.application_generate_entity.inputs,
                    runner.application_generate_entity.query,
                ),
            ),
            patch.object(runner, "handle_annotation_reply", return_value=annotation_reply),
            patch.object(runner, "_publish_event", side_effect=publish),
            patch.object(runner, "_complete_with_stream_output"),
        ):
            runner.prepare()
        event.remove(Session, "after_commit", record_commit)

        assert events == ["commit", "publish"]

    @staticmethod
    def test_run_closes_scoped_session_before_workflow_run(
        build_runner: AdvancedChatAppRunner, sqlite_session_factory: sessionmaker[Session]
    ) -> None:
        runner = build_runner
        events: list[str] = []

        @contextmanager
        def observed_session() -> Generator[Session]:
            with sqlite_session_factory() as session:
                yield session
            events.append("close")

        workflow_entry = MagicMock()

        def run_workflow(**kwargs: object) -> Iterator[object]:
            events.append("run")
            return iter([])

        workflow_entry.run.side_effect = run_workflow

        with (
            patch.object(module, "create_session", observed_session),
            patch.object(module, "RedisChannel"),
            patch.object(module, "redis_client"),
            patch.object(module, "WorkflowEntry", return_value=workflow_entry),
            patch.object(
                runner,
                "handle_input_moderation",
                return_value=(
                    False,
                    runner.application_generate_entity.inputs,
                    runner.application_generate_entity.query,
                ),
            ),
            patch.object(runner, "handle_annotation_reply", return_value=False),
            patch.object(runner, "_initialize_conversation_variables", return_value=[]),
            patch.object(runner, "_init_graph", return_value=MagicMock()),
        ):
            prepared = runner.prepare()
            assert prepared is not None
            assert events[-1] == "close"
            list(prepared.entry.run())

        assert events[-2:] == ["close", "run"]
