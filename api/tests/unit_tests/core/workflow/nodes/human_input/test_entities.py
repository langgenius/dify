"""
Unit tests for human input node entities.
"""

from __future__ import annotations

import json
from collections.abc import Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock

import pytest
from flask import Flask
from pydantic import ValidationError
from pytest_mock import MockerFixture
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.apps.advanced_chat.generate_response_converter import AdvancedChatAppGenerateResponseConverter
from core.app.apps.advanced_chat.generate_task_pipeline import (
    AdvancedChatAppGenerateTaskPipeline,
    ConversationSnapshot,
    MessageSnapshot,
    WorkflowSnapshot,
)
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.workflow_app_runner import WorkflowBasedAppRunner
from core.app.entities.app_invoke_entities import (
    DIFY_RUN_CONTEXT_KEY,
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
)
from core.app.entities.queue_entities import (
    AppQueueEvent,
    QueueHumanInputFormFilledEvent,
    QueueNodeSucceededEvent,
    QueueWorkflowStartedEvent,
    WorkflowQueueMessage,
)
from core.repositories.human_input_repository import (
    FormCreateParams,
    HumanInputFormEntity,
    HumanInputFormRecipientEntity,
    HumanInputFormRepository,
    HumanInputFormSubmissionRepository,
)
from core.workflow.human_input_adapter import (
    DeliveryMethodType,
    EmailDeliveryConfig,
    EmailDeliveryMethod,
    EmailRecipients,
    EmailRecipientType,
    ExternalRecipient,
    MemberRecipient,
    WebAppDeliveryMethod,
    _WebAppDeliveryConfig,
    parse_human_input_delivery_methods,
)
from core.workflow.node_runtime import DifyHumanInputNodeRuntime
from core.workflow.nodes.human_input._exc import ExtensionsNotSetErrorValueError
from core.workflow.nodes.human_input.boundary import HumanInputFormEventFilter
from core.workflow.nodes.human_input.callback import DifyHITLCallback
from core.workflow.nodes.human_input.entities import (
    DateInputConfig,
    DateTimeInputConfig,
    FileInputConfig,
    FileListInputConfig,
    FormDefinition,
    HumanInputNodeData,
    ParagraphInputConfig,
    SelectInputConfig,
    StringListSource,
    StringSource,
    UserActionConfig,
    validate_iso_date,
    validate_iso_datetime,
)
from core.workflow.nodes.human_input.enums import HumanInputFormStatus, TimeoutUnit, ValueSourceType
from core.workflow.system_variables import build_system_variables
from core.workflow.workflow_entry import WorkflowEntry, iter_dify_graph_engine_events
from graphon.engine import Engine
from graphon.engine.command import InMemoryChannel
from graphon.engine.filter import EngineEventFilterContext, filter_engine_events
from graphon.engine_events import (
    EngineEvent,
    GraphEdgeSkippedEvent,
    GraphEdgeTakenEvent,
    NodeRunHumanInputFormFilledEvent,
)
from graphon.entities import WorkflowStartReason
from graphon.enums import WorkflowNodeExecutionMetadataKey
from graphon.file import File, FileTransferMethod, FileType
from graphon.graph import Graph
from graphon.node_events import NodeRunResult, PauseRequestedEvent
from graphon.node_events.node import StreamCompletedEvent
from graphon.nodes.answer.answer_node import AnswerNode
from graphon.nodes.answer.entities import AnswerNodeData
from graphon.nodes.end.end_node import EndNode
from graphon.nodes.end.entities import EndNodeData
from graphon.nodes.human_input.human_input_node import HumanInputNode
from graphon.nodes.protocols import FileReferenceFactoryProtocol
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.start.start_node import StartNode
from graphon.runtime import InitParams, ReadOnlyRuntimeStateWrapper, RuntimeState, VariablePool
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.variables.segments import ArrayFileSegment, FileSegment, StringSegment
from libs.datetime_utils import naive_utc_now
from libs.helper import compact_generate_response
from models.account import Account, TenantAccountJoin, TenantAccountRole
from models.enums import ConversationFromSource, MessageStatus
from models.human_input import EmailMemberRecipientPayload, HumanInputDelivery, HumanInputForm, RecipientType
from models.model import AppMode
from tests.helpers.unit.model_factories import make_account, make_message, make_tenant
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


def test_form_definition_dump_keeps_public_json_shape() -> None:
    definition = FormDefinition(
        form_content="Please confirm",
        inputs=[ParagraphInputConfig(output_variable_name="name")],
        user_actions=[UserActionConfig(id="approve", title="Approve")],
        rendered_content="rendered",
        expiration_time=datetime(2024, 1, 1, tzinfo=UTC),
        default_values={"name": "Alice"},
        node_title="Ask Name",
        display_in_ui=True,
    )

    assert definition.model_dump(mode="json") == {
        "form_content": "Please confirm",
        "inputs": [{"type": "paragraph", "output_variable_name": "name", "default": None}],
        "user_actions": [{"id": "approve", "title": "Approve", "button_style": "default"}],
        "rendered_content": "rendered",
        "expiration_time": "2024-01-01T00:00:00Z",
        "default_values": {"name": "Alice"},
        "node_title": "Ask Name",
        "display_in_ui": True,
    }


def test_custom_file_input_requires_extensions() -> None:
    with pytest.raises(ExtensionsNotSetErrorValueError):
        FileInputConfig(
            output_variable_name="attachment",
            allowed_file_types=[FileType.CUSTOM],
            allowed_file_extensions=[],
        )


def test_date_and_datetime_input_configs_preserve_string_defaults() -> None:
    date_input = DateInputConfig(
        output_variable_name="due_date",
        default=StringSource(type=ValueSourceType.CONSTANT, value="2026-11-25"),
    )
    datetime_input = DateTimeInputConfig(
        output_variable_name="meeting_at",
        default=StringSource(type=ValueSourceType.VARIABLE, selector=["start", "meeting_at"], value=""),
    )

    assert date_input.type == FormInputType.DATE
    assert datetime_input.type == FormInputType.DATETIME

    definition = FormDefinition(
        form_content="{{#$output.due_date#}} {{#$output.meeting_at#}}",
        inputs=[date_input, datetime_input],
        user_actions=[UserActionConfig(id="approve", title="Approve")],
        rendered_content="rendered",
        expiration_time=_dify_owned_contracts_datetime(2024, 1, 1, tzinfo=UTC),
    )
    restored = TypeAdapter(FormDefinition).validate_json(json.dumps(definition.model_dump(mode="json")))
    assert isinstance(restored.inputs[0], DateInputConfig)
    assert restored.inputs[0].default is not None
    assert restored.inputs[0].default.value == "2026-11-25"
    assert isinstance(restored.inputs[1], DateTimeInputConfig)
    assert restored.inputs[1].default is not None
    assert list(restored.inputs[1].default.selector) == ["start", "meeting_at"]


@pytest.mark.parametrize("valid_value", ["2026-11-25", "2024-02-29"])
def test_validate_iso_date_accepts_valid_dates(valid_value: str) -> None:
    assert validate_iso_date(valid_value) == valid_value


@pytest.mark.parametrize(
    "invalid_value",
    ["", "2026-02-29", "2026-13-01", "2026/11/25", "2026-11-25T10:00:00Z", "11-25-2026"],
)
def test_validate_iso_date_rejects_invalid_dates(invalid_value: str) -> None:
    with pytest.raises(ValueError, match=r"Invalid date format|day is out of range|month must be"):
        validate_iso_date(invalid_value)


@pytest.mark.parametrize(
    "valid_value",
    [
        "2026-11-25T14:30:00Z",
        "2026-11-25T14:30:00.000Z",
        "2026-11-25T14:30+05:30",
        "2026-11-25 14:30",
    ],
)
def test_validate_iso_datetime_accepts_valid_datetimes(valid_value: str) -> None:
    assert validate_iso_datetime(valid_value) == valid_value


@pytest.mark.parametrize(
    "invalid_value",
    ["", "2026-11-25", "2026-02-30T10:00:00Z", "not-a-datetime"],
)
def test_validate_iso_datetime_rejects_invalid_datetimes(invalid_value: str) -> None:
    with pytest.raises(ValueError, match=r"Invalid datetime format|day is out of range|month must be"):
        validate_iso_datetime(invalid_value)


@dataclass
class _InMemoryFormEntity(HumanInputFormEntity):
    form_id: str
    rendered: str
    token: str | None = None
    action_id: str | None = None
    data: Mapping[str, Any] | None = None
    is_submitted: bool = False
    status_value: HumanInputFormStatus = HumanInputFormStatus.WAITING
    created: datetime = field(default_factory=naive_utc_now)
    expiration: datetime = field(default_factory=lambda: naive_utc_now() + timedelta(days=1))

    @property
    def id(self) -> str:
        return self.form_id

    @property
    def submission_token(self) -> str | None:
        return self.token

    @property
    def recipients(self) -> list[HumanInputFormRecipientEntity]:
        return []

    @property
    def rendered_content(self) -> str:
        return self.rendered

    @property
    def selected_action_id(self) -> str | None:
        return self.action_id

    @property
    def created_at(self) -> datetime:
        return self.created

    @property
    def submitted_data(self) -> Mapping[str, Any] | None:
        return self.data

    @property
    def submitted(self) -> bool:
        return self.is_submitted

    @property
    def status(self) -> HumanInputFormStatus:
        return self.status_value

    @property
    def expiration_time(self) -> datetime:
        return self.expiration


class InMemoryHumanInputFormRepository(HumanInputFormRepository):
    """Minimal in-memory repository for Dify-owned HumanInputNode behavior tests."""

    def __init__(self) -> None:
        self.created_forms: list[_InMemoryFormEntity] = []
        self._forms_by_node_id: dict[str, _InMemoryFormEntity] = {}

    def create_form(self, params: FormCreateParams) -> HumanInputFormEntity:
        form_id = f"form-{len(self.created_forms) + 1}"
        entity = _InMemoryFormEntity(
            form_id=form_id,
            rendered=params.rendered_content,
            token=f"token-{form_id}",
        )
        self.created_forms.append(entity)
        self._forms_by_node_id[params.node_id] = entity
        return entity

    def get_form(self, node_id: str) -> HumanInputFormEntity | None:
        return self._forms_by_node_id.get(node_id)

    def mark_timeout(self, node_id: str, *, form_id: str) -> HumanInputFormEntity:
        raise AssertionError(f"unexpected timeout in submission scenario: node={node_id}, form={form_id}")

    def set_submission(self, *, action_id: str, form_data: Mapping[str, Any] | None = None) -> None:
        if not self.created_forms:
            raise AssertionError("no form has been created to attach submission data")
        entity = self.created_forms[-1]
        entity.action_id = action_id
        entity.data = form_data or {}
        entity.is_submitted = True
        entity.status_value = HumanInputFormStatus.SUBMITTED


class _TestFileReferenceFactory(FileReferenceFactoryProtocol):
    """Build graph-layer file objects without touching Dify persistence in unit tests."""

    def build_from_mapping(self, *, mapping: Mapping[str, Any]) -> File:
        return File(
            file_id=mapping.get("id"),
            file_type=FileType(mapping["type"]),
            transfer_method=FileTransferMethod(mapping["transfer_method"]),
            remote_url=mapping.get("remote_url") or mapping.get("url"),
            related_id=mapping.get("related_id") or mapping.get("upload_file_id"),
            filename=mapping.get("filename"),
            extension=mapping.get("extension"),
            mime_type=mapping.get("mime_type"),
            size=mapping.get("size", -1),
        )


def _build_runtime_state() -> RuntimeState:
    return RuntimeState(
        workflow_id="workflow",
        variable_pool=VariablePool.from_bootstrap(
            system_variables=build_system_variables(app_id="app", workflow_execution_id="run-1"),
        ),
        start_at=0.0,
    )


def _build_init_params(
    invoke_from: InvokeFrom, *, user_id: str = "user", user_from: UserFrom = UserFrom.ACCOUNT
) -> InitParams:
    return InitParams(
        workflow_id="workflow",
        graph_config={"nodes": [], "edges": []},
        run_context={
            DIFY_RUN_CONTEXT_KEY: {
                "tenant_id": "tenant",
                "app_id": "app",
                "user_id": user_id,
                "user_from": user_from,
                "invoke_from": invoke_from,
            }
        },
        call_depth=0,
    )


def _build_runtime_node(
    node_data: HumanInputNodeData,
    *,
    init_params: InitParams,
    runtime_state: RuntimeState,
    runtime: DifyHumanInputNodeRuntime,
) -> HumanInputNode:
    """Build a node with the runtime's delivery and display decisions."""
    callback = DifyHITLCallback(
        form_repository=runtime.build_form_repository(),
        node_data=node_data,
        delivery_methods=runtime._resolve_delivery_methods(node_data=node_data),
        display_in_ui=runtime._display_in_ui(node_data=node_data),
        file_reference_factory=_TestFileReferenceFactory(),
    )
    return HumanInputNode(
        node_id="human",
        data=node_data,
        init_params=init_params,
        runtime_state=runtime_state,
        hitl_callback=callback,
    )


class TestUserAction:
    """Test UserActionConfig entity."""

    def test_user_action_length_boundaries(self):
        """Test user action id and title length boundaries."""
        action = UserActionConfig(id="a" * 20, title="b" * 100)

        assert action.id == "a" * 20
        assert action.title == "b" * 100

    @pytest.mark.parametrize(
        ("field_name", "value"),
        [
            ("id", "a" * 21),
            ("title", "b" * 101),
        ],
    )
    def test_user_action_length_limits(self, field_name: str, value: str):
        """User action fields should enforce max length."""
        data = {"id": "approve", "title": "Approve"}
        data[field_name] = value

        with pytest.raises(ValidationError) as exc_info:
            UserActionConfig.model_validate(data)

        errors = exc_info.value.errors()
        assert any(error["loc"] == (field_name,) and error["type"] == "string_too_long" for error in errors)


class TestHumanInputNodeData:
    """Test HumanInputNodeData entity."""

    @pytest.mark.parametrize(
        ("timeout", "timeout_unit", "expected"),
        [
            (24, TimeoutUnit.HOUR, datetime(2025, 1, 2)),
            (1, TimeoutUnit.DAY, datetime(2025, 1, 2)),
            (3, TimeoutUnit.DAY, datetime(2025, 1, 4)),
        ],
    )
    def test_expiration_time_uses_configured_timeout(self, timeout: int, timeout_unit: TimeoutUnit, expected: datetime):
        node_data = HumanInputNodeData(title="Test Node", timeout=timeout, timeout_unit=timeout_unit)

        assert node_data.expiration_time(datetime(2025, 1, 1)) == expected

    def test_node_data_with_multiple_delivery_methods(self):
        """Node data does not declare delivery methods, but must carry all of them, including disabled ones."""
        delivery_methods = [
            WebAppDeliveryMethod(enabled=True, config=_WebAppDeliveryConfig()),
            EmailDeliveryMethod(
                enabled=False,
                config=EmailDeliveryConfig(
                    subject="Hi there", body="", recipients=EmailRecipients(include_bound_group=True)
                ),
            ),
        ]

        node_data = HumanInputNodeData(title="Test Node", delivery_methods=delivery_methods)

        assert parse_human_input_delivery_methods(node_data) == delivery_methods

    def test_node_data_defaults(self):
        """Test node data with default values."""
        node_data = HumanInputNodeData(title="Test Node")

        assert node_data.title == "Test Node"
        assert node_data.desc is None
        assert node_data.model_dump().get("delivery_methods") is None
        assert node_data.form_content == ""
        assert node_data.inputs == []
        assert node_data.user_actions == []
        assert node_data.timeout == 36
        assert node_data.timeout_unit == TimeoutUnit.HOUR

    def test_duplicate_input_output_variable_name_raises_validation_error(self):
        """Duplicate form input output_variable_name should raise validation error."""
        duplicate_inputs = [
            ParagraphInputConfig(output_variable_name="content"),
            ParagraphInputConfig(output_variable_name="content"),
        ]

        with pytest.raises(ValidationError, match="duplicated output_variable_name 'content'"):
            HumanInputNodeData(title="Test Node", inputs=duplicate_inputs)

    def test_duplicate_user_action_ids_raise_validation_error(self):
        """Duplicate user action ids should raise validation error."""
        duplicate_actions = [
            UserActionConfig(id="submit", title="Submit"),
            UserActionConfig(id="submit", title="Submit Again"),
        ]

        with pytest.raises(ValidationError, match="duplicated user action id 'submit'"):
            HumanInputNodeData(title="Test Node", user_actions=duplicate_actions)

    def test_extract_outputs_field_names(self):
        content = r"""This is titile {{#start.title#}}

        A content is required:

        {{#$output.content#}}

        A ending is required:

        {{#$output.ending#}}
        """

        node_data = HumanInputNodeData(title="Human Input", form_content=content)
        field_names = node_data.outputs_field_names()
        assert field_names == ["content", "ending"]


class TestRecipients:
    """Test email recipient entities."""

    @pytest.mark.parametrize("include_bound_group", [True, False])
    def test_email_recipients_keep_items_with_or_without_bound_group(self, include_bound_group: bool):
        recipients = EmailRecipients(
            include_bound_group=include_bound_group,
            items=[
                MemberRecipient(reference_id="test-user-123"),
                ExternalRecipient(email="external@example.com"),
                ExternalRecipient(email="test@example.com"),
            ],
        )

        assert recipients.model_dump(mode="json") == {
            "include_bound_group": include_bound_group,
            "items": [
                {"type": "member", "reference_id": "test-user-123"},
                {"type": "external", "email": "external@example.com"},
                {"type": "external", "email": "test@example.com"},
            ],
        }

    def test_legacy_recipient_keys_are_rejected(self):
        with pytest.raises(ValidationError):
            MemberRecipient(type=EmailRecipientType.MEMBER, user_id="user-123")

        recipients = EmailRecipients(whole_workspace=True, items=[])
        assert recipients.include_bound_group is True
        assert recipients.items == []


class TestHumanInputNodeVariableResolution:
    """Tests for the form that HumanInputNode requests when it pauses."""

    @pytest.fixture(autouse=True)
    def _workspace_member(self, sqlite_session_factory: sessionmaker[Session]) -> None:
        with sqlite_session_factory.begin() as session:
            session.add_all(
                [
                    make_account(account_id="user-123"),
                    make_tenant(tenant_id="tenant"),
                    TenantAccountJoin(tenant_id="tenant", account_id="user-123", role=TenantAccountRole.NORMAL),
                ]
            )

    @staticmethod
    def _request_form(
        sessions: sessionmaker[Session],
        node_data: HumanInputNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState | None = None,
    ) -> tuple[FormDefinition, list[HumanInputDelivery]]:
        """Run the node until it pauses and return the stored form with its configured deliveries."""
        node = _build_runtime_node(
            node_data,
            init_params=init_params,
            runtime_state=runtime_state or _build_runtime_state(),
            runtime=DifyHumanInputNodeRuntime(init_params.run_context, workflow_execution_id_getter=lambda: "run-1"),
        )

        pause_event = next(node._run())

        with sessions() as session:
            form = session.scalars(select(HumanInputForm)).one()
            deliveries = session.scalars(
                select(HumanInputDelivery)
                .where(HumanInputDelivery.form_id == form.id, HumanInputDelivery.delivery_config_id.is_not(None))
                .options(selectinload(HumanInputDelivery.recipients))
            ).all()
        assert isinstance(pause_event, PauseRequestedEvent)
        # The engine-level pause reason must not carry a submission token.
        assert pause_event.reason.model_dump(mode="json") == {
            "TYPE": "hitl_required",
            "session_id": form.id,
            "node_id": "human",
            "node_title": "Human Input",
        }
        return FormDefinition.model_validate_json(form.form_definition), list(deliveries)

    def test_resolves_variable_defaults(self, sqlite_session_factory: sessionmaker[Session]):
        runtime_state = _build_runtime_state()
        runtime_state.variable_pool.add(("start", "name"), "Jane Doe")
        node_data = HumanInputNodeData(
            title="Human Input",
            form_content="Provide your name",
            inputs=[
                ParagraphInputConfig(
                    output_variable_name="user_name",
                    default=StringSource(type=ValueSourceType.VARIABLE, selector=["start", "name"]),
                ),
                ParagraphInputConfig(
                    output_variable_name="user_email",
                    default=StringSource(type=ValueSourceType.CONSTANT, value="foo@example.com"),
                ),
            ],
            user_actions=[UserActionConfig(id="submit", title="Submit")],
        )

        definition, _ = self._request_form(
            sqlite_session_factory,
            node_data,
            init_params=_build_init_params(InvokeFrom.DEBUGGER),
            runtime_state=runtime_state,
        )

        assert definition.default_values == {"user_name": "Jane Doe"}

    def test_debugger_shows_form_in_ui_without_webapp_delivery(self, sqlite_session_factory: sessionmaker[Session]):
        node_data = HumanInputNodeData(
            title="Human Input",
            form_content="Provide your name",
            inputs=[],
            user_actions=[UserActionConfig(id="submit", title="Submit")],
        )

        definition, deliveries = self._request_form(
            sqlite_session_factory, node_data, init_params=_build_init_params(InvokeFrom.DEBUGGER)
        )

        assert definition.display_in_ui is True
        assert deliveries == []

    def test_webapp_runtime_keeps_form_visible_in_ui_when_webapp_delivery_is_enabled(
        self, sqlite_session_factory: sessionmaker[Session]
    ):
        definition, deliveries = self._request_form(
            sqlite_session_factory,
            HumanInputNodeData.model_validate(
                {
                    "type": "human-input",
                    "title": "Human Input",
                    "form_content": "Provide your name",
                    "inputs": [],
                    "user_actions": [{"id": "submit", "title": "Submit"}],
                    "delivery_methods": [{"enabled": True, "type": "webapp", "config": {}}],
                }
            ),
            init_params=_build_init_params(InvokeFrom.WEB_APP, user_id="end-user-1", user_from=UserFrom.END_USER),
        )

        assert definition.display_in_ui is True
        [delivery] = deliveries
        assert delivery.delivery_method_type == DeliveryMethodType.WEBAPP
        assert [recipient.recipient_type for recipient in delivery.recipients] == [RecipientType.STANDALONE_WEB_APP]

    def test_debugger_debug_mode_overrides_email_recipients(self, sqlite_session_factory: sessionmaker[Session]):
        node_data = HumanInputNodeData(
            title="Human Input",
            form_content="Provide your name",
            inputs=[],
            user_actions=[UserActionConfig(id="submit", title="Submit")],
            delivery_methods=[
                EmailDeliveryMethod(
                    enabled=True,
                    config=EmailDeliveryConfig(
                        recipients=EmailRecipients(
                            include_bound_group=False,
                            items=[ExternalRecipient(type=EmailRecipientType.EXTERNAL, email="target@example.com")],
                        ),
                        subject="Subject",
                        body="Body",
                        debug_mode=True,
                    ),
                )
            ],
        )

        _, deliveries = self._request_form(
            sqlite_session_factory,
            node_data,
            init_params=_build_init_params(InvokeFrom.DEBUGGER, user_id="user-123"),
        )

        [delivery] = deliveries
        method = EmailDeliveryMethod.model_validate_json(delivery.channel_payload)
        assert method.config.model_dump(mode="json") == {
            "recipients": {
                "include_bound_group": False,
                "items": [{"type": "member", "reference_id": "user-123"}],
            },
            "subject": "Subject",
            "body": "Body",
            "debug_mode": True,
        }
        [recipient] = delivery.recipients
        member = EmailMemberRecipientPayload.model_validate_json(recipient.recipient_payload)
        assert member == EmailMemberRecipientPayload(user_id="user-123", email="test@example.com")


class TestHumanInputNodeRenderedContent:
    """Tests for rendering submitted content."""

    @staticmethod
    def _pause_and_submit(
        node_data: HumanInputNodeData, *, action_id: str, form_data: Mapping[str, Any]
    ) -> NodeRunResult:
        """Run one node instance twice: until it pauses, then again after the form is submitted."""
        form_repository = InMemoryHumanInputFormRepository()
        init_params = _build_init_params(InvokeFrom.DEBUGGER)
        node = _build_runtime_node(
            node_data,
            init_params=init_params,
            runtime_state=_build_runtime_state(),
            runtime=DifyHumanInputNodeRuntime(init_params.run_context, form_repository=form_repository),
        )
        [pause_event] = node._run()
        assert isinstance(pause_event, PauseRequestedEvent)

        form_repository.set_submission(action_id=action_id, form_data=form_data)

        [completed_event] = node._run()
        assert isinstance(completed_event, StreamCompletedEvent)
        return completed_event.node_run_result

    def test_replaces_outputs_placeholders_after_submission(self):
        node_data = HumanInputNodeData(
            title="Human Input",
            form_content="Name: {{#$output.name#}}",
            inputs=[ParagraphInputConfig(output_variable_name="name")],
            user_actions=[UserActionConfig(id="approve", title="Approve")],
        )

        node_run_result = self._pause_and_submit(node_data, action_id="approve", form_data={"name": "Alice"})

        assert node_run_result.edge_source_handle == "approve"
        assert node_run_result.outputs == {
            "name": StringSegment(value="Alice"),
            "__action_id": StringSegment(value="approve"),
            "__action_value": StringSegment(value="Approve"),
            "__rendered_content": StringSegment(value="Name: Alice"),
        }

    def test_resume_restores_file_outputs_as_runtime_segments(self):
        node_data = HumanInputNodeData(
            title="Human Input",
            form_content=(
                "Decision: {{#$output.decision#}}\n"
                "Attachment: {{#$output.attachment#}}\n"
                "Attachments: {{#$output.attachments#}}"
            ),
            inputs=[
                SelectInputConfig(
                    output_variable_name="decision",
                    option_source=StringListSource(type="constant", value=["approve", "reject"]),
                ),
                FileInputConfig(output_variable_name="attachment"),
                FileListInputConfig(output_variable_name="attachments", number_limits=2),
            ],
            user_actions=[UserActionConfig(id="approve", title="Approve")],
        )

        node_run_result = self._pause_and_submit(
            node_data,
            action_id="approve",
            form_data={
                "decision": "approve",
                "attachment": _remote_file("document", "resume.pdf", ".pdf", "application/pdf"),
                "attachments": [
                    _remote_file("image", "a.png", ".png", "image/png"),
                    _remote_file("image", "b.png", ".png", "image/png"),
                ],
            },
        )

        assert node_run_result.outputs["decision"] == StringSegment(value="approve")
        assert node_run_result.outputs["__rendered_content"] == StringSegment(
            value="Decision: approve\nAttachment: [file]\nAttachments: [2 files]"
        )
        assert isinstance(node_run_result.outputs["attachment"], FileSegment)
        assert node_run_result.outputs["attachment"].value.filename == "resume.pdf"
        assert isinstance(node_run_result.outputs["attachments"], ArrayFileSegment)
        assert [file.filename for file in node_run_result.outputs["attachments"].value] == ["a.png", "b.png"]


def _remote_file(file_type: str, filename: str, extension: str, mime_type: str) -> dict[str, str]:
    return {
        "type": file_type,
        "transfer_method": "remote_url",
        "remote_url": f"https://example.com/{filename}",
        "filename": filename,
        "extension": extension,
        "mime_type": mime_type,
    }


def _persist_form(
    sessions: sessionmaker[Session],
    *,
    form_id: str,
    app_id: str,
    node_id: str,
    expiration_time: datetime,
    status: HumanInputFormStatus,
) -> None:
    definition = FormDefinition(form_content="content", rendered_content="content", expiration_time=expiration_time)
    form = HumanInputForm(
        tenant_id="tenant",
        app_id=app_id,
        workflow_run_id="run-1",
        node_id=node_id,
        form_definition=definition.model_dump_json(),
        rendered_content="content",
        expiration_time=expiration_time,
        status=status,
    )
    form.id = form_id
    with sessions.begin() as session:
        session.add(form)


class _FakeFormRepository:
    def __init__(self, form: _InMemoryFormEntity) -> None:
        self._form = form

    def get_form(self, *_args, **_kwargs):
        return self._form

    def mark_timeout(self, _node_id: str, *, form_id: str):
        assert form_id == self._form.id
        self._form.status_value = HumanInputFormStatus.TIMEOUT
        return self._form


def _build_node_with_form(node_id: str, node_data: HumanInputNodeData, form: _InMemoryFormEntity) -> HumanInputNode:
    node = HumanInputNode(
        node_id=node_id,
        data=node_data,
        init_params=_build_init_params(InvokeFrom.SERVICE_API),
        runtime_state=_build_runtime_state(),
        hitl_callback=DifyHITLCallback(
            form_repository=_FakeFormRepository(form),
            node_data=node_data,
            file_reference_factory=_TestFileReferenceFactory(),
        ),
    )
    node.bind_execution_id("00000000-0000-4000-8000-000000000001")
    return node


def _build_node(
    form_content: str = (
        "Please enter your name:\n\n{{#$output.name#}}\n"
        "Decision: {{#$output.decision#}}\n"
        "Attachment: {{#$output.attachment#}}\n"
        "Attachments: {{#$output.attachments#}}"
    ),
    *,
    with_inputs: bool = True,
    node_id: str = "node-1",
) -> HumanInputNode:
    inputs = [
        ParagraphInputConfig(output_variable_name="name"),
        SelectInputConfig(
            output_variable_name="decision",
            option_source=StringListSource(type="constant", value=["approve", "reject"]),
        ),
        FileInputConfig(output_variable_name="attachment"),
        FileListInputConfig(output_variable_name="attachments", number_limits=2),
    ]
    submitted_data = {
        "name": "Alice",
        "decision": "approve",
        "attachment": _remote_file("document", "resume.pdf", ".pdf", "application/pdf"),
        "attachments": [_remote_file("image", "a.png", ".png", "image/png")],
    }
    return _build_node_with_form(
        node_id,
        HumanInputNodeData(
            title="Human Input",
            form_content=form_content,
            inputs=inputs if with_inputs else [],
            user_actions=[UserActionConfig(id="Accept", title="Approve")],
        ),
        _InMemoryFormEntity(
            form_id="form-1",
            rendered=form_content,
            action_id="Accept",
            data=submitted_data if with_inputs else {},
            is_submitted=True,
            status_value=HumanInputFormStatus.SUBMITTED,
        ),
    )


def _build_timeout_node(
    expiration_time: datetime | None = None,
    *,
    status: HumanInputFormStatus = HumanInputFormStatus.TIMEOUT,
    node_id: str = "node-1",
) -> HumanInputNode:
    return _build_node_with_form(
        node_id,
        HumanInputNodeData(
            title="Human Input",
            form_content="Please enter your name:\n\n{{#$output.name#}}",
            inputs=[ParagraphInputConfig(output_variable_name="name")],
            user_actions=[UserActionConfig(id="Accept", title="Approve")],
        ),
        _InMemoryFormEntity(
            form_id="form-1",
            rendered="content",
            status_value=status,
            expiration=expiration_time or naive_utc_now() - timedelta(minutes=1),
        ),
    )


def _publish_node_events(node: HumanInputNode) -> list[AppQueueEvent]:
    return _publish_graph_events(
        _filter_human_input_events(node.run(), node=node),
        graph=Graph(root_node=node),
        runtime_state=node.runtime_state,
    )


def _filter_human_input_events(events: Iterable[EngineEvent], *, node: HumanInputNode | None = None):
    node = node or _build_node()
    return filter_engine_events(
        events,
        context=EngineEventFilterContext(
            graph=Graph(root_node=node),
            runtime_state=ReadOnlyRuntimeStateWrapper(node.runtime_state),
        ),
        filters=[HumanInputFormEventFilter(form_repository=HumanInputFormSubmissionRepository())],
    )


@pytest.mark.parametrize("event_type", [GraphEdgeTakenEvent, GraphEdgeSkippedEvent])
def test_human_input_filter_forwards_traversals_without_waiting_for_completion(event_type):
    started, _ = list(_build_node().run())
    edge = event_type(frame_id=ROOT_FRAME_ID, edge_id="human-answer", source_node_id="node-1", target_node_id="answer")
    edge_forwarded = False

    def source() -> Generator[EngineEvent]:
        yield started
        yield edge
        assert edge_forwarded, "The traversal must be forwarded before consuming more upstream events"

    events = iter(_filter_human_input_events(source()))
    assert next(events) == started
    assert next(events) == edge
    edge_forwarded = True
    assert list(events) == []


def test_form_events_keep_titles_for_interleaved_executions_of_one_node():
    node = _build_node()
    started, succeeded = list(node.run())
    first_start = started.model_copy(update={"id": "first", "node_title": "First approval"})
    second_start = started.model_copy(update={"id": "second", "node_title": "Second approval"})
    first_result = succeeded.model_copy(
        update={
            "id": "first",
            "container_id": "loop-1",
            "node_run_result": succeeded.node_run_result.model_copy(
                update={"metadata": {WorkflowNodeExecutionMetadataKey.LOOP_ID: "loop-1"}}
            ),
        }
    )
    second_result = succeeded.model_copy(
        update={
            "id": "second",
            "container_id": "iteration-2",
            "node_run_result": succeeded.node_run_result.model_copy(
                update={"metadata": {WorkflowNodeExecutionMetadataKey.ITERATION_ID: "iteration-2"}}
            ),
        }
    )

    filtered = list(_filter_human_input_events([first_start, second_start, second_result, first_result], node=node))
    form_events = [event for event in filtered if isinstance(event, NodeRunHumanInputFormFilledEvent)]
    assert [(event.id, event.container_id, event.node_run_result.metadata) for event in form_events] == [
        ("second", "iteration-2", second_result.node_run_result.metadata),
        ("first", "loop-1", first_result.node_run_result.metadata),
    ]
    events = _publish_graph_events(filtered, graph=Graph(root_node=node), runtime_state=node.runtime_state)

    filled = [event for event in events if isinstance(event, QueueHumanInputFormFilledEvent)]
    assert [(event.form_id, event.node_title) for event in filled] == [
        ("second", "Second approval"),
        ("first", "First approval"),
    ]
    completed = [event for event in events if isinstance(event, QueueNodeSucceededEvent)]
    assert [(event.node_execution_id, event.in_loop_id, event.in_iteration_id) for event in completed] == [
        ("second", None, "iteration-2"),
        ("first", "loop-1", None),
    ]


class _EventQueue(AppQueueManager):
    """Record events and replay a finite stream without starting a watchdog."""

    def __init__(self, invoke_from: InvokeFrom, runtime_state: RuntimeState) -> None:
        self.invoke_from = invoke_from
        self.graph_runtime_state = runtime_state
        self.events: list[AppQueueEvent] = []

    def _publish(self, event: AppQueueEvent, pub_from: PublishFrom) -> None:
        assert pub_from in {PublishFrom.APPLICATION_MANAGER, PublishFrom.TASK_PIPELINE}
        self.events.append(event)

    def listen(self) -> Generator[WorkflowQueueMessage]:
        for event in self.events:
            yield WorkflowQueueMessage(task_id="task-1", app_mode=AppMode.ADVANCED_CHAT, event=event)


def _publish_graph_events(
    events: Iterable[EngineEvent], *, graph: Graph, runtime_state: RuntimeState
) -> list[AppQueueEvent]:
    queue_manager = _EventQueue(InvokeFrom.WEB_APP, runtime_state)
    runner = WorkflowBasedAppRunner(
        queue_manager=queue_manager,
        app_id="app",
        knowledge_retrieval=make_knowledge_retriever(),
    )
    workflow_entry = WorkflowEntry(
        graph_config={},
        graph=graph,
        call_depth=0,
        graph_runtime_state=runtime_state,
    )
    for event in events:
        runner.handle_event(workflow_entry, event)
    return queue_manager.events


def _sse_payloads(
    events: Sequence[AppQueueEvent],
    invoke_from: InvokeFrom,
    app: Flask,
    sessions: sessionmaker[Session],
    runtime_state: RuntimeState | None = None,
) -> list[dict[str, Any]]:
    generate_entity = AdvancedChatAppGenerateEntity(
        task_id="task-1",
        app_config=WorkflowUIBasedAppConfig(
            tenant_id="tenant",
            app_id="app",
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_id="workflow",
        ),
        inputs={},
        query="hello",
        files=[],
        user_id="user",
        stream=True,
        invoke_from=invoke_from,
        workflow_run_id="run-1",
    )
    if runtime_state is None:
        runtime_state = RuntimeState(
            workflow_id="workflow",
            variable_pool=VariablePool.from_bootstrap(
                system_variables=build_system_variables(workflow_execution_id="run-1")
            ),
            start_at=0,
        )
    queue_manager = _EventQueue(invoke_from, runtime_state)
    queue_manager.events.extend(events)
    with sessions.begin() as session:
        session.add(
            make_message(
                app_id="app",
                inputs={},
                query="hello",
                message={},
                answer="",
                status=MessageStatus.PAUSED,
                message_unit_price=Decimal(0),
                answer_unit_price=Decimal(0),
                total_price=Decimal(0),
                currency="USD",
                from_source=ConversationFromSource.API,
            )
        )
        has_form = session.scalar(select(HumanInputForm.id).where(HumanInputForm.workflow_run_id == "run-1"))
    if has_form is None:
        for event in events:
            if isinstance(event, QueueHumanInputFormFilledEvent):
                _persist_form(
                    sessions,
                    form_id=event.form_id,
                    app_id="app",
                    node_id=event.node_id,
                    expiration_time=naive_utc_now() + timedelta(days=1),
                    status=HumanInputFormStatus.SUBMITTED,
                )
    pipeline = AdvancedChatAppGenerateTaskPipeline(
        application_generate_entity=generate_entity,
        workflow=WorkflowSnapshot(id="workflow", tenant_id="tenant", features_dict={}),
        queue_manager=queue_manager,
        conversation=ConversationSnapshot(id="conversation-1", mode=AppMode.ADVANCED_CHAT),
        message=MessageSnapshot(
            id="message-1", query="hello", created_at=naive_utc_now(), status=MessageStatus.PAUSED, answer=""
        ),
        user=Account(name="tester", email="tester@example.com"),
        stream=True,
        dialogue_count=1,
        draft_var_saver_factory=MagicMock(),
    )
    with app.test_request_context():
        if not any(isinstance(event, QueueWorkflowStartedEvent) for event in events):
            list(
                pipeline._handle_workflow_started_event(
                    QueueWorkflowStartedEvent(reason=WorkflowStartReason.RESUMPTION)
                )
            )
        response = compact_generate_response(
            BaseAppGenerator.convert_to_event_stream(
                AdvancedChatAppGenerateResponseConverter.convert(
                    pipeline._to_stream_response(pipeline._process_stream_response()), invoke_from
                )
            )
        )
        assert response.mimetype == "text/event-stream"
        return [
            json.loads(line.removeprefix("data: ")) for line in response.get_data(as_text=True).splitlines() if line
        ]


@pytest.mark.parametrize("invoke_from", [InvokeFrom.DEBUGGER, InvokeFrom.WEB_APP], ids=["full", "simple"])
def test_submitted_human_input_reaches_response_stream(
    invoke_from: InvokeFrom, app: Flask, sqlite_session_factory: sessionmaker[Session]
):
    events = _publish_node_events(_build_node())

    payloads = _sse_payloads(events, invoke_from, app, sqlite_session_factory)

    # Dify's original HumanInputNode (9c339239850) emitted the form event
    # before node completion; its runner and task pipeline preserved that order.
    assert [payload["event"] for payload in payloads] == [
        "node_started",
        "human_input_form_filled",
        "node_finished",
    ]
    payload = payloads[1]
    assert payload["workflow_run_id"] == "run-1"
    assert payload["data"]["form_id"] == "00000000-0000-4000-8000-000000000001"
    assert payload["data"]["node_id"] == "node-1"
    assert payload["data"]["node_title"] == "Human Input"
    assert payload["data"]["action_id"] == "Accept"
    assert payload["data"]["action_text"] == "Approve"
    assert payload["data"]["rendered_content"] == (
        "Please enter your name:\n\nAlice\nDecision: approve\nAttachment: [file]\nAttachments: [1 files]"
    )
    submitted_data = payload["data"]["submitted_data"]
    assert submitted_data["name"] == "Alice"
    assert submitted_data["decision"] == "approve"
    assert submitted_data["attachment"]["filename"] == "resume.pdf"
    assert submitted_data["attachment"]["type"] == "document"
    assert submitted_data["attachment"]["transfer_method"] == "remote_url"
    assert submitted_data["attachments"][0]["filename"] == "a.png"
    assert submitted_data["attachments"][0]["type"] == "image"


def test_button_only_human_input_reaches_response_stream(app: Flask, sqlite_session_factory: sessionmaker[Session]):
    events = _publish_node_events(_build_node("Approve deployment?", with_inputs=False))

    payloads = _sse_payloads(events, InvokeFrom.WEB_APP, app, sqlite_session_factory)

    assert [payload["event"] for payload in payloads] == [
        "node_started",
        "human_input_form_filled",
        "node_finished",
    ]
    assert payloads[1]["data"]["rendered_content"] == "Approve deployment?"
    assert payloads[1]["data"]["submitted_data"] == {}
    assert payloads[1]["data"]["action_id"] == "Accept"


@pytest.mark.parametrize("status", [HumanInputFormStatus.TIMEOUT, HumanInputFormStatus.WAITING])
def test_timed_out_human_input_reaches_response_stream(
    status: HumanInputFormStatus, sqlite_session_factory: sessionmaker[Session], app: Flask
):
    expiration_time = datetime(2025, 1, 1)
    for form_id, expiration in (
        ("previous-execution", datetime(2024, 1, 1)),
        ("00000000-0000-4000-8000-000000000001", expiration_time),
    ):
        _persist_form(
            sqlite_session_factory,
            form_id=form_id,
            app_id="app",
            node_id="node-1",
            expiration_time=expiration,
            status=status,
        )

    events = _publish_node_events(_build_timeout_node(expiration_time, status=status))

    payloads = _sse_payloads(events, InvokeFrom.WEB_APP, app, sqlite_session_factory)
    assert [payload["event"] for payload in payloads] == [
        "node_started",
        "human_input_form_timeout",
        "node_finished",
    ]
    assert payloads[1]["data"] == {
        "form_id": "00000000-0000-4000-8000-000000000001",
        "node_id": "node-1",
        "node_title": "Human Input",
        "expiration_time": 1735689600,
    }


@pytest.mark.parametrize("timed_out", [False, True])
@pytest.mark.parametrize("terminal", ["end", "answer"])
def test_human_input_completion_and_referenced_answer_reach_response_stream(
    timed_out: bool, terminal: str, mocker: MockerFixture, app: Flask, sqlite_session_factory: sessionmaker[Session]
):
    expiration_time = datetime(2025, 1, 1)
    node = (
        _build_timeout_node(expiration_time, node_id="human")
        if timed_out
        else _build_node("Approve?", with_inputs=False, node_id="human")
    )
    runtime_state = node.runtime_state
    runtime_state.variable_pool.add(["sys", "workflow_execution_id"], StringSegment(value="run-1"))
    init_params = InitParams(workflow_id="workflow", graph_config={}, run_context={}, call_depth=0)
    start = StartNode(
        node_id="start",
        data=StartNodeData(title="Start", variables=[]),
        init_params=init_params,
        runtime_state=runtime_state,
    )
    if terminal == "answer":
        terminal_node = AnswerNode(
            node_id="answer",
            data=AnswerNodeData(title="Answer", answer="Action: {{#human.__action_id#}}"),
            init_params=init_params,
            runtime_state=runtime_state,
        )
    else:
        terminal_node = EndNode(
            node_id="end",
            data=EndNodeData(title="End", outputs=[]),
            init_params=init_params,
            runtime_state=runtime_state,
        )
    graph = (
        Graph.new()
        .add_root(start)
        .add_node(node, from_node_id="start")
        .add_node(terminal_node, from_node_id=node.id, source_handle="__timeout" if timed_out else "Accept")
        .build()
    )
    engine = Engine(
        graph=graph,
        runtime_state=runtime_state,
        command_channel=InMemoryChannel(),
        workers=1,
    )
    bind_execution_id = node.bind_execution_id

    def bind_form(execution_id: str) -> None:
        bind_execution_id(execution_id)
        _persist_form(
            sqlite_session_factory,
            form_id=execution_id,
            app_id="app",
            node_id=node.id,
            expiration_time=expiration_time,
            status=HumanInputFormStatus.TIMEOUT if timed_out else HumanInputFormStatus.SUBMITTED,
        )

    mocker.patch.object(node, "bind_execution_id", side_effect=bind_form)

    events = _publish_graph_events(iter_dify_graph_engine_events(engine), graph=graph, runtime_state=runtime_state)
    payloads = _sse_payloads(events, InvokeFrom.WEB_APP, app, sqlite_session_factory, runtime_state)

    form_event = "human_input_form_timeout" if timed_out else "human_input_form_filled"
    lifecycle_events = [payload for payload in payloads if payload["event"] != "message"]
    assert [(payload["event"], payload.get("data", {}).get("node_id")) for payload in lifecycle_events] == [
        ("workflow_started", None),
        ("node_started", "start"),
        ("node_finished", "start"),
        ("node_started", node.id),
        (form_event, node.id),
        ("node_finished", node.id),
        ("node_started", terminal),
        ("node_finished", terminal),
        ("message_end", None),
        ("workflow_finished", None),
    ]
    answer = "".join(payload["answer"] for payload in payloads if payload["event"] == "message")
    expected_answer = "Action: " + ("" if timed_out else "Accept")
    assert answer == (expected_answer if terminal == "answer" else "")
    assert payloads[-1]["data"]["status"] == "succeeded"


@pytest.mark.parametrize("form_owner", [None, ("other-app", "node-1"), ("app", "other-node")])
def test_timeout_rejects_missing_or_unrelated_form(
    form_owner: tuple[str, str] | None, sqlite_session_factory: sessionmaker[Session]
):
    if form_owner is not None:
        app_id, node_id = form_owner
        _persist_form(
            sqlite_session_factory,
            form_id="00000000-0000-4000-8000-000000000001",
            app_id=app_id,
            node_id=node_id,
            expiration_time=datetime(2025, 1, 1),
            status=HumanInputFormStatus.TIMEOUT,
        )

    with pytest.raises(ValueError, match="Cannot resolve timed-out human input form"):
        _publish_node_events(_build_timeout_node())
