"""Draft template sending against real workspace repositories, without provider I/O."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from unittest.mock import Mock, create_autospec
from urllib.parse import urlsplit

import pytest
from pydantic import JsonValue
from resend.exceptions import ResendError
from sqlalchemy import delete, event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.human_input_v2.entities import DebugChannel, EmailProviderType, IMProvider
from core.human_input_v2.im_integration.adapters.entities import MessageAccepted, MessageSendingError
from core.human_input_v2.im_integration.adapters.message_locator import MessageLocator
from core.human_input_v2.im_integration.adapters.protocols import IMProviderAdapter
from core.human_input_v2.resolved_form import ParagraphInput, SelectInput
from core.human_input_v2.shared.values import AccountId, TenantId
from core.workflow.nodes.human_input.enums import HumanInputFormKind, HumanInputFormStatus
from enums import DeploymentEdition
from extensions.ext_mail import Mail
from graphon.variables.segments import ArrayStringSegment, StringSegment
from graphon.variables.variables import StringVariable
from libs.datetime_utils import naive_utc_now
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.human_input_v2 import (
    ContactSubjectType,
    HumanInputContactIdentity,
    HumanInputDelivery,
    HumanInputEmailProvider,
    HumanInputForm,
    HumanInputIMBinding,
    HumanInputIMBindingWorkspaceOverride,
    HumanInputIMChannel,
    HumanInputIMIdentity,
    HumanInputRecipient,
    IMIdentityRawPayload,
)
from models.model import App, AppMode
from models.workflow import Workflow, WorkflowDraftVariable, WorkflowType
from repositories.human_input_v2.channel_credentials import ChannelEncryptedCredentials
from repositories.human_input_v2.delivery_repository import (
    EmailTargetSnapshot,
    IMUserTargetSnapshot,
    SubmissionAuthType,
)
from repositories.human_input_v2.email_channel.entities import ResendCredentials
from repositories.human_input_v2.email_channel.ports import EmailProviderOperationError
from repositories.human_input_v2.email_channel.repository import SQLAlchemyEmailChannelRepository
from repositories.human_input_v2.im_channel_repository import IMChannel, IMChannelId, IMChannelStatus, WebhookId
from repositories.human_input_v2.sqlalchemy_delivery_repository import SQLAlchemyDeliveryRepository
from repositories.human_input_v2.sqlalchemy_im_channel_repository import WorkspaceIMChannelWriter
from services.human_input_v2 import email_client, message_template_test_service
from services.human_input_v2.form_service import HumanInputDeliveryTestFormService
from services.human_input_v2.message_template_test_service import (
    MessageTemplateSendError,
    MessageTemplateTestError,
    MessageTemplateTestService,
)
from services.human_input_v2.resend_channel import ResendProviderGateway
from services.human_input_v2.submission_service import (
    HumanInputFormError,
    HumanInputFormErrorCode,
    HumanInputSubmissionService,
)
from services.workflow_draft_variable_service import DraftVarLoader
from tests.helpers.unit.core.human_input_v2.slack import SlackApiServer, make_slack_adapter

_TENANT = TenantId("00000000-0000-0000-0000-000000000001")
_ACCOUNT = AccountId("00000000-0000-0000-0000-000000000002")
_APP = "00000000-0000-0000-0000-000000000003"
_CHANNEL = IMChannelId("00000000-0000-0000-0000-000000000004")
_CONTACT = "00000000-0000-0000-0000-000000000005"
_IDENTITY = "00000000-0000-0000-0000-000000000006"
_NOW = datetime(2026, 9, 11)


@dataclass
class _Context:
    service: MessageTemplateTestService
    sessions: sessionmaker[Session]
    gateway: Mock
    adapter: Mock
    adapter_errors: list[Exception] = field(default_factory=list)
    requested_channels: list[IMChannel] = field(default_factory=list)

    def template(
        self,
        subject: str,
        body: str,
        *,
        version: str = "2",
        form_content: str = "Please review\n\n{{#$output.note#}}",
    ) -> None:
        with self.sessions.begin() as session:
            workflow = session.query(Workflow).one()
            workflow.graph = json.dumps(
                {
                    "nodes": [
                        {
                            "id": "approval",
                            "data": {
                                "type": "human-input",
                                "version": version,
                                "title": "Approval",
                                "message_template": {"subject": subject, "body": body},
                                "recipients_spec": [{"type": "onetime_email", "email": "other@example.com"}],
                                "debug_mode": {"enabled": False, "channels": []},
                                "form_content": form_content,
                                "inputs": [{"type": "paragraph", "output_variable_name": "note"}],
                                "user_actions": [{"id": "approve", "title": "Approve"}],
                            },
                        }
                    ],
                    "edges": [],
                }
            )

    def send(self, channel: DebugChannel = DebugChannel.EMAIL, /, **kwargs: JsonValue) -> None:
        self.service.send_test(app_id=_APP, node_id="approval", channel=channel, inputs=kwargs)

    def request_url(self, channel: DebugChannel = DebugChannel.EMAIL) -> str:
        message = (
            self.gateway.send_message.call_args.kwargs["html"]
            if channel is DebugChannel.EMAIL
            else self.adapter.messaging.send_text.call_args.args[1]
        )
        return _request_url(message)


def _request_url(message: str) -> str:
    match = re.search(r"https://console\.example\.com/human-input/[A-Za-z0-9_-]+", message)
    assert match is not None, message
    return match.group()


@pytest.fixture
def context(monkeypatch: pytest.MonkeyPatch, sqlite_engine: Engine) -> _Context:
    engine = sqlite_engine
    sessions = sessionmaker(engine, expire_on_commit=False)
    gateway = create_autospec(ResendProviderGateway, instance=True)
    monkeypatch.setattr(ResendProviderGateway, "send_message", gateway.send_message)
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.CLOUD)
    adapter = create_autospec(IMProviderAdapter, instance=True)
    adapter_errors: list[Exception] = []
    requested_channels: list[IMChannel] = []

    def adapter_factory(_channel: IMChannel) -> IMProviderAdapter:
        requested_channels.append(_channel)
        if adapter_errors:
            raise adapter_errors[0]
        return adapter

    service = MessageTemplateTestService(
        session_factory=sessions,
        tenant_id=_TENANT,
        account_id=_ACCOUNT,
        account_email="editor@example.com",
        email_repository_factory=SQLAlchemyEmailChannelRepository,
        im_adapter_factory=adapter_factory,
        form_service=HumanInputDeliveryTestFormService(
            session_factory=sessions,
            tenant_id=_TENANT,
            account_id=_ACCOUNT,
            variable_loader_factory=lambda app_id: DraftVarLoader(
                engine=engine, app_id=app_id, tenant_id=str(_TENANT), user_id=str(_ACCOUNT)
            ),
        ),
    )
    monkeypatch.setattr(
        "core.helper.encrypter.decrypt_token",
        lambda _tenant_id, _token: json.dumps({"api_key": "decrypted-key"}),
    )
    monkeypatch.setattr(dify_config, "CONSOLE_WEB_URL", "https://console.example.com/")
    with sessions.begin() as session:
        account = Account(name="Editor", email="editor@example.com", status=AccountStatus.ACTIVE)
        account.id = str(_ACCOUNT)
        tenant = Tenant(name="Workspace")
        tenant.id = str(_TENANT)
        contact = HumanInputContactIdentity(subject_type=ContactSubjectType.ACCOUNT, account_id=str(_ACCOUNT))
        contact.id = _CONTACT
        session.add_all(
            [
                account,
                tenant,
                App(
                    id=_APP,
                    tenant_id=str(_TENANT),
                    name="Approval App",
                    mode=AppMode.WORKFLOW,
                    enable_site=True,
                    enable_api=True,
                ),
                contact,
                TenantAccountJoin(tenant_id=str(_TENANT), account_id=str(_ACCOUNT), role=TenantAccountRole.NORMAL),
                Workflow(
                    tenant_id=str(_TENANT),
                    app_id=_APP,
                    type=WorkflowType.WORKFLOW,
                    version="draft",
                    graph="{}",
                    _features="{}",
                    created_by=str(_ACCOUNT),
                ),
                HumanInputEmailProvider(
                    tenant_id=str(_TENANT),
                    provider=EmailProviderType.RESEND,
                    sender_email="approvals@example.com",
                    sender_name="Approvals",
                    encrypted_credentials=ChannelEncryptedCredentials(ciphertext="key"),
                ),
            ]
        )
        WorkspaceIMChannelWriter(session, _TENANT, _ACCOUNT).create(
            IMChannel(
                id=_CHANNEL,
                created_at=_NOW,
                updated_at=_NOW,
                provider=IMProvider.SLACK,
                provider_tenant_id="slack-workspace",
                encrypted_credentials=ChannelEncryptedCredentials(ciphertext="key"),
                app_identifier="slack-app",
                webhook_id=WebhookId("webhook"),
                config_version=1,
                status=IMChannelStatus.CONNECTED,
                status_reason=None,
            )
        )
        identity = HumanInputIMIdentity(
            channel_id=str(_CHANNEL),
            provider_user_id="editor-slack-id",
            raw_payload=IMIdentityRawPayload({}),
            last_seen_sync_run_id="00000000-0000-0000-0000-000000000007",
            last_seen_at=_NOW,
        )
        identity.id = _IDENTITY
        session.add_all(
            [identity, HumanInputIMBinding(channel_id=str(_CHANNEL), contact_id=_CONTACT, im_identity_id=_IDENTITY)]
        )
    active_connections: set[object] = set()
    event.listen(engine, "begin", lambda conn: active_connections.add(conn))
    event.listen(engine, "rollback", lambda conn: active_connections.discard(conn))
    event.listen(engine, "commit", lambda conn: active_connections.discard(conn))

    def accepted(*_args: object, **_kwargs: object) -> MessageAccepted:
        assert not active_connections, "Provider I/O must happen after database transactions close"
        return MessageAccepted(MessageLocator("provider-message"))

    gateway.send_message.side_effect = accepted
    adapter.messaging.send_text.side_effect = accepted
    result = _Context(service, sessions, gateway, adapter, adapter_errors, requested_channels)
    result.template("Review {{#start.name#}}", "Please review {{#url#}}")
    return result


def test_email_renders_and_sends_only_to_editor_with_a_real_test_form(
    context: _Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    # URL-safe base64 encodes this prefix as `_g_-`, which Markdown can parse as emphasis.
    monkeypatch.setattr(secrets, "token_bytes", lambda _size: bytes.fromhex("fe0ffe" + "a1" * 29))
    context.send(**{"#start.name#": "Alice\r\nBcc: other@example.com"})

    candidate = context.gateway.send_message.call_args.args[0]
    assert candidate.credentials.api_key == "decrypted-key"
    assert str(candidate.sender_email) == "approvals@example.com"
    sent = context.gateway.send_message.call_args.kwargs
    assert sent["to"] == "editor@example.com"
    assert sent["subject"] == "Review Alice Bcc: other@example.com"
    token = urlsplit(context.request_url()).path.rsplit("/", 1)[1]
    form = HumanInputSubmissionService(session_factory=context.sessions).get_console_form(
        account_id=_ACCOUNT, form_token=token
    )
    assert form.form_kind is HumanInputFormKind.DELIVERY_TEST
    assert form.workflow_run_id is None
    assert form.node_execution_id is None
    assert form.resolved_form.title == "Approval"
    assert form.resolved_form.legacy_form_content == "Please review\n\n{{#$output.note#}}"
    assert form.resolved_form.actions[0].id == "approve"
    with context.sessions() as session:
        recipient = session.query(HumanInputRecipient).one()
        assert recipient.subject_value == _CONTACT
    assert not context.requested_channels


@dataclass
class _RecordingMailClient:
    messages: list[dict[str, str]] = field(default_factory=list)
    failure: ResendError | None = None

    def send(self, message: dict[str, str], /) -> None:
        """Record the validated message, or raise the configured provider error."""
        if self.failure is not None:
            raise self.failure
        self.messages.append(message)


@pytest.fixture
def global_mail_client(monkeypatch: pytest.MonkeyPatch) -> _RecordingMailClient:
    """Use an initialized global Mail with an in-memory transport for this test."""
    client = _RecordingMailClient()
    mail = Mail(client, default_send_from="approvals@example.com")
    monkeypatch.setattr(email_client, "mail", mail)
    monkeypatch.setattr(message_template_test_service, "mail", mail)
    return client


def test_enterprise_sends_editor_form_link_with_global_mail_without_workspace_provider(
    context: _Context, global_mail_client: _RecordingMailClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enterprise delivers to the editor through global mail when no workspace provider exists."""
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.ENTERPRISE)
    with context.sessions.begin() as session:
        session.execute(delete(HumanInputEmailProvider))

    assert DebugChannel.EMAIL in context.service.list_channels()
    context.send(**{"#start.name#": "Alice"})

    assert len(global_mail_client.messages) == 1
    sent = global_mail_client.messages[0]
    assert sent["to"] == "editor@example.com"
    assert sent["subject"] == "Review Alice"
    token = urlsplit(_request_url(sent["html"])).path.rsplit("/", 1)[1]
    form = HumanInputSubmissionService(session_factory=context.sessions).get_console_form(
        account_id=_ACCOUNT, form_token=token
    )
    assert form.form_kind is HumanInputFormKind.DELIVERY_TEST


def test_cloud_without_workspace_provider_rejects_before_creating_form_even_with_global_mail(
    context: _Context, global_mail_client: _RecordingMailClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cloud without a workspace provider rejects the request before creating a form or sending mail."""
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.CLOUD)
    with context.sessions.begin() as session:
        session.execute(delete(HumanInputEmailProvider))

    with pytest.raises(MessageTemplateTestError, match="configured"):
        context.send(**{"#start.name#": "Alice"})

    assert not global_mail_client.messages
    with context.sessions() as session:
        assert session.query(HumanInputForm).count() == 0


def test_enterprise_global_provider_rejection_is_reported_as_a_send_failure(
    context: _Context, global_mail_client: _RecordingMailClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A global provider rejection raises a send error with provider details withheld."""
    monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.ENTERPRISE)
    global_mail_client.failure = ResendError(403, "forbidden", "private-provider-detail", "")

    with pytest.raises(MessageTemplateSendError) as raised:
        context.send(**{"#start.name#": "Alice"})

    assert "private-provider-detail" not in str(raised.value)


def test_email_template_test_uses_complete_encrypted_credentials(
    context: _Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cryptography.fernet import Fernet

    from core.helper import encrypter
    from core.human_input_v2.shared import NormalizedEmail
    from repositories.human_input_v2.email_channel.entities import ResendCandidate
    from services.human_input_v2.email_credential_codec import seal_email_credentials

    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _tenant, token: cipher.encrypt(token.encode()).decode())
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _tenant, token: cipher.decrypt(token.encode()).decode())
    candidate = ResendCandidate(
        NormalizedEmail("encrypted@example.com"), "Encrypted Sender", ResendCredentials(api_key="complete-api-key")
    )
    with context.sessions.begin() as session:
        record = session.query(HumanInputEmailProvider).one()
        record.sender_email = str(candidate.sender_email)
        record.sender_name = candidate.sender_name
        record.encrypted_credentials = seal_email_credentials(_TENANT, candidate.credentials)

    context.send(**{"#start.name#": "Alice"})

    assert context.gateway.send_message.call_args.args[0] == candidate
    with context.sessions() as session:
        assert session.query(HumanInputEmailProvider).one().config_version == 1


def test_email_preserves_markdown_headings_and_approval_link(context: _Context) -> None:
    context.template("### HITL v2 Migration Check", "# H1\n\n## H2\n\n[Migration approval]({{#url#}})")

    context.send()

    sent = context.gateway.send_message.call_args.kwargs
    assert sent["html"] == (
        f'<h1>H1</h1>\n<h2>H2</h2>\n<p><a href="{context.request_url()}">Migration approval</a></p>'
    )


@pytest.mark.parametrize("channel", [DebugChannel.EMAIL, DebugChannel.SLACK])
def test_test_link_submits_only_its_frozen_form_without_resuming_a_workflow(
    context: _Context, monkeypatch: pytest.MonkeyPatch, channel: DebugChannel
) -> None:
    from tasks.app_generate.workflow_execute_task import resume_app_execution

    resumed_calls: list[dict[str, object]] = []

    def resumed(*, kwargs: dict[str, object]) -> None:
        resumed_calls.append(kwargs)

    monkeypatch.setattr(resume_app_execution, "apply_async", resumed)
    context.send(channel, **{"#start.name#": "Alice"})
    token = urlsplit(context.request_url(channel)).path.rsplit("/", 1)[1]
    submissions = HumanInputSubmissionService(session_factory=context.sessions)
    original = submissions.get_console_form(account_id=_ACCOUNT, form_token=token)
    context.template("Edited subject", "Edited body {{#url#}}", form_content="Edited form")
    assert submissions.get_console_form(account_id=_ACCOUNT, form_token=token).resolved_form == original.resolved_form

    submissions.submit_console_form(
        account_id=_ACCOUNT, form_token=token, action="approve", inputs={"note": "Approved"}
    )

    with context.sessions() as session:
        form = session.query(HumanInputForm).one()
        assert form.status is HumanInputFormStatus.SUBMITTED
        assert form.selected_action_id == "approve"
        assert form.raw_submission_inputs is not None
        assert json.loads(form.raw_submission_inputs) == {"note": "Approved"}
        delivery = session.query(HumanInputDelivery).one()
        assert delivery.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token not in delivery.target_snapshot.model_dump_json()
    assert not resumed_calls
    with pytest.raises(HumanInputFormError) as submitted:
        submissions.get_console_form(account_id=_ACCOUNT, form_token=token)
    assert submitted.value.code is HumanInputFormErrorCode.ALREADY_SUBMITTED


@pytest.mark.parametrize("channel", [DebugChannel.EMAIL, DebugChannel.SLACK])
def test_test_link_requires_its_editors_current_workspace_membership(context: _Context, channel: DebugChannel) -> None:
    context.send(channel, **{"#start.name#": "Alice"})
    token = urlsplit(context.request_url(channel)).path.rsplit("/", 1)[1]
    submissions = HumanInputSubmissionService(session_factory=context.sessions)
    with pytest.raises(HumanInputFormError) as another_editor:
        submissions.get_console_form(account_id=AccountId("00000000-0000-0000-0000-000000000099"), form_token=token)
    assert another_editor.value.code is HumanInputFormErrorCode.NOT_FOUND
    with context.sessions.begin() as session:
        session.execute(delete(TenantAccountJoin))
    with pytest.raises(HumanInputFormError) as removed_member:
        submissions.get_console_form(account_id=_ACCOUNT, form_token=token)
    assert removed_member.value.code is HumanInputFormErrorCode.NOT_FOUND


def test_each_send_creates_a_separate_test_form_and_link(context: _Context) -> None:
    context.send(**{"#start.name#": "Alice"})
    first_url = context.request_url()
    context.send(**{"#start.name#": "Alice"})
    assert context.request_url() != first_url
    with context.sessions() as session:
        assert session.query(HumanInputForm).count() == 2
        assert session.query(HumanInputDelivery).count() == 2


def test_test_form_obeys_node_and_global_deadlines(context: _Context) -> None:
    before = naive_utc_now()
    context.send(**{"#start.name#": "Alice"})
    after = naive_utc_now()
    token = urlsplit(context.request_url()).path.rsplit("/", 1)[1]
    form = HumanInputSubmissionService(session_factory=context.sessions).get_console_form(
        account_id=_ACCOUNT, form_token=token
    )
    assert before + timedelta(hours=36) <= form.expiration_time <= after + timedelta(hours=36)
    global_timeout = timedelta(seconds=dify_config.HUMAN_INPUT_GLOBAL_TIMEOUT_SECONDS)
    assert before + global_timeout <= form.global_timeout_deadline <= after + global_timeout


def test_test_form_resolves_form_only_draft_values_and_message_test_overrides(context: _Context) -> None:
    with context.sessions.begin() as session:
        workflow = session.query(Workflow).one()
        graph = json.loads(workflow.graph)
        node = graph["nodes"][0]["data"]
        node["form_content"] = "Review {{#start.name#}}: {{#draft.context#}}\n{{#$output.note#}}\n{{#$output.choice#}}"
        node["inputs"] = [
            {
                "type": "paragraph",
                "output_variable_name": "note",
                "default": {"type": "variable", "selector": ["draft", "context"]},
            },
            {
                "type": "select",
                "output_variable_name": "choice",
                "option_source": {"type": "variable", "selector": ["draft", "choices"]},
            },
        ]
        workflow.graph = json.dumps(graph)
        session.add_all(
            [
                WorkflowDraftVariable.new_node_variable(
                    app_id=_APP,
                    user_id=str(_ACCOUNT),
                    node_id="draft",
                    name=name,
                    value=value,
                    node_execution_id="00000000-0000-0000-0000-000000000009",
                )
                for name, value in (
                    ("context", StringSegment(value="Saved context")),
                    ("choices", ArrayStringSegment(value=["Yes", "No"])),
                )
            ]
        )
    context.send(**{"#start.name#": "Alice"})
    token = urlsplit(context.request_url()).path.rsplit("/", 1)[1]
    form = HumanInputSubmissionService(session_factory=context.sessions).get_console_form(
        account_id=_ACCOUNT, form_token=token
    )
    assert form.resolved_form.legacy_form_content == (
        "Review Alice: Saved context\n{{#$output.note#}}\n{{#$output.choice#}}"
    )
    paragraph = next(part for part in form.resolved_form.parts if isinstance(part, ParagraphInput))
    assert paragraph.resolved_default_value == "Saved context"
    select = next(part for part in form.resolved_form.parts if isinstance(part, SelectInput))
    assert select.options == ("Yes", "No")


@pytest.mark.parametrize("content", ["Review {{#draft.missing#}}", "Review {{#env.missing#}}"])
def test_missing_form_variable_rejects_before_creating_or_sending(context: _Context, content: str) -> None:
    context.template("Review", "Open {{#url#}}", form_content=content)

    with pytest.raises(MessageTemplateTestError, match="unavailable"):
        context.send()

    context.gateway.send_message.assert_not_called()
    with context.sessions() as session:
        assert session.query(HumanInputForm).count() == 0
        assert session.query(HumanInputDelivery).count() == 0


def test_invalid_form_definition_rejects_before_creating_or_sending(context: _Context) -> None:
    context.template("Review", "Open {{#url#}}", form_content="{{#$output.missing#}}")

    with pytest.raises(MessageTemplateTestError, match="valid.*form"):
        context.send()

    context.gateway.send_message.assert_not_called()
    with context.sessions() as session:
        assert session.query(HumanInputForm).count() == 0


@pytest.mark.parametrize("channel", [DebugChannel.EMAIL, DebugChannel.SLACK])
def test_failed_grant_storage_rolls_back_the_form_and_prevents_send(
    context: _Context, monkeypatch: pytest.MonkeyPatch, channel: DebugChannel
) -> None:
    def reject_delivery(*_args: object, **_kwargs: object) -> None:
        raise SQLAlchemyError("Storage unavailable")

    monkeypatch.setattr(SQLAlchemyDeliveryRepository, "create_delivery", reject_delivery)

    with pytest.raises(SQLAlchemyError):
        context.send(channel, **{"#start.name#": "Alice"})

    with context.sessions() as session:
        assert session.query(HumanInputForm).count() == 0
        assert session.query(HumanInputRecipient).count() == 0
        assert session.query(HumanInputDelivery).count() == 0
    context.gateway.send_message.assert_not_called()
    context.adapter.messaging.send_text.assert_not_called()
    if channel is DebugChannel.SLACK:
        context.adapter.close.assert_called_once()


def test_im_uses_current_editors_binding_and_closes_adapter(context: _Context) -> None:
    context.send(DebugChannel.SLACK, **{"#start.name#": "Alice"})
    context.adapter.messaging.send_text.assert_called_once_with(
        "editor-slack-id", f"Please review {context.request_url(DebugChannel.SLACK)}", subject="Review Alice"
    )
    context.adapter.close.assert_called_once()
    context.gateway.send_message.assert_not_called()
    with context.sessions() as session:
        delivery = session.query(HumanInputDelivery).one()
        binding = session.query(HumanInputIMBinding).one()
        assert isinstance(delivery.target_snapshot, IMUserTargetSnapshot)
        assert delivery.target_snapshot.im_binding_id == binding.id


def test_im_template_test_logs_send_rejection(
    context: _Context,
    monkeypatch: pytest.MonkeyPatch,
    slack_api_server: SlackApiServer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    state = slack_api_server.state
    state.enqueue(
        "chat.postMessage",
        {"ok": False, "error": "channel_not_found", "detail": "private provider response"},
    )
    adapter, _ = make_slack_adapter(monkeypatch, slack_api_server)
    context.adapter.messaging.send_text.side_effect = adapter.messaging.send_text
    context.adapter.close.side_effect = adapter.close
    context.template("Review {{#start.name#}}", "private request body {{#url#}}")

    with pytest.raises(MessageTemplateSendError, match=r"^The IM provider did not accept the test message\.$"):
        context.send(DebugChannel.SLACK, **{"#start.name#": "Alice"})

    assert len(state.requests_for("chat.postMessage")) == 1
    context.adapter.close.assert_called_once()
    assert "im_provider=slack" in caplog.text
    assert "operation=send_text" in caplog.text
    assert "provider_error_code='channel_not_found'" in caplog.text
    assert "http_status=200" in caplog.text
    assert "private provider response" in caplog.text
    assert "private request body" not in caplog.text
    assert "https://console.example.com/human-input/" not in caplog.text


@pytest.mark.parametrize("channel", list(DebugChannel))
def test_requested_debug_channel_selects_the_notification_and_access_target(
    context: _Context, channel: DebugChannel
) -> None:
    with context.sessions.begin() as session:
        workflow = session.query(Workflow).one()
        graph = json.loads(workflow.graph)
        node = graph["nodes"][0]["data"]
        node["recipients_spec"] = [{"type": "dynamic_email", "selector": ["upstream", "missing"]}]
        node["debug_mode"] = {"enabled": True, "channels": ["feishu"]}
        workflow.graph = json.dumps(graph)
        if channel is not DebugChannel.EMAIL:
            session.query(HumanInputIMChannel).one().provider = IMProvider(channel.value)

    context.send(channel, **{"#start.name#": "Alice"})

    with context.sessions() as session:
        delivery = session.query(HumanInputDelivery).one()
        assert delivery.auth_type is SubmissionAuthType.CONSOLE
        if channel is DebugChannel.EMAIL:
            assert isinstance(delivery.target_snapshot, EmailTargetSnapshot)
            assert delivery.target_snapshot.email_address == "editor@example.com"
        else:
            assert isinstance(delivery.target_snapshot, IMUserTargetSnapshot)
            assert delivery.target_snapshot.im_provider.value == channel.value
            assert delivery.target_snapshot.im_provider_user_id == "editor-slack-id"
    if channel is DebugChannel.EMAIL:
        context.gateway.send_message.assert_called_once()
        assert not context.requested_channels
    else:
        context.adapter.messaging.send_text.assert_called_once()
        context.gateway.send_message.assert_not_called()
        context.adapter.close.assert_called_once()
    assert context.request_url(channel)


@pytest.mark.parametrize(
    ("subject", "expected_subject"),
    [
        ("### HITL v2 Migration Check", "### HITL v2 Migration Check"),
        ("**Review** {{#start.name#}}", "**Review** _Alice_"),
        ("[Review](https://example.com) &copy;", "[Review](https://example.com) &copy;"),
        (r"`Review` C:\approvals", r"`Review` C:\approvals"),
    ],
)
def test_im_subject_stays_literal_while_body_renders_markdown(
    context: _Context, subject: str, expected_subject: str
) -> None:
    context.template(subject, "# H1\n\n## H2\n\n[Approval]({{#url#}})")

    context.send(DebugChannel.SLACK, **{"#start.name#": "_Alice_"})

    context.adapter.messaging.send_text.assert_called_once_with(
        "editor-slack-id",
        f"# H1\n\n## H2\n\n[Approval]({context.request_url(DebugChannel.SLACK)})",
        subject=expected_subject,
    )


@pytest.mark.parametrize("provider", [IMProvider.DING_TALK, IMProvider.WE_COM])
def test_plain_text_im_does_not_expose_markdown_escapes(context: _Context, provider: IMProvider) -> None:
    with context.sessions.begin() as session:
        session.query(HumanInputIMChannel).one().provider = provider
    context.template("### Review **Alice**", "Open {{#url#}}")

    context.send(DebugChannel(provider.value))

    context.adapter.messaging.send_text.assert_called_once_with(
        "editor-slack-id", f"Open {context.request_url(DebugChannel(provider.value))}", subject="### Review **Alice**"
    )


@pytest.mark.parametrize("channel", [DebugChannel.EMAIL, DebugChannel.SLACK])
def test_provider_failure_is_reported_without_leaking_provider_details(
    context: _Context, channel: DebugChannel
) -> None:
    context.gateway.send_message.side_effect = EmailProviderOperationError("private-provider-detail")
    context.adapter.messaging.send_text.side_effect = None
    context.adapter.messaging.send_text.return_value = MessageSendingError("private-provider-detail")
    with pytest.raises(MessageTemplateSendError) as raised:
        context.send(channel, **{"#start.name#": "Alice"})
    assert "private-provider-detail" not in str(raised.value)
    if channel is DebugChannel.SLACK:
        context.adapter.close.assert_called_once()


@pytest.mark.parametrize(
    "missing",
    [
        HumanInputEmailProvider,
        HumanInputIMChannel,
        HumanInputIMBinding,
        HumanInputIMIdentity,
        HumanInputContactIdentity,
        TenantAccountJoin,
    ],
)
def test_missing_channel_or_current_editor_binding_prevents_send(
    context: _Context,
    missing: type[
        HumanInputEmailProvider
        | HumanInputIMChannel
        | HumanInputIMBinding
        | HumanInputIMIdentity
        | HumanInputContactIdentity
        | TenantAccountJoin
    ],
) -> None:
    with context.sessions.begin() as session:
        session.execute(delete(missing))
    channel = DebugChannel.EMAIL if missing is HumanInputEmailProvider else DebugChannel.SLACK
    with pytest.raises(MessageTemplateTestError):
        context.send(channel, **{"#start.name#": "Alice"})
    context.gateway.send_message.assert_not_called()
    assert not context.requested_channels


def test_other_im_provider_is_not_silently_substituted(context: _Context) -> None:
    with pytest.raises(MessageTemplateTestError, match="not configured"):
        context.send(DebugChannel.FEISHU, **{"#start.name#": "Alice"})
    assert not context.requested_channels


@pytest.mark.parametrize("version", ["1", "3"])
def test_other_node_versions_are_rejected(context: _Context, version: str) -> None:
    context.template("Review", "Body", version=version)
    with pytest.raises(MessageTemplateTestError):
        context.send()
    context.gateway.send_message.assert_not_called()


def test_missing_variable_rejects_before_any_send(context: _Context) -> None:
    with pytest.raises(MessageTemplateTestError, match="start.name"):
        context.send()
    context.gateway.send_message.assert_not_called()


def test_other_workspace_draft_is_inaccessible(context: _Context) -> None:
    with context.sessions.begin() as session:
        session.query(Workflow).one().tenant_id = "00000000-0000-0000-0000-000000000099"
    with pytest.raises(MessageTemplateTestError, match="not found"):
        context.send(**{"#start.name#": "Alice"})
    context.gateway.send_message.assert_not_called()


def test_input_values_are_not_interpreted_as_template_tokens(context: _Context) -> None:
    context.template("Review", "{{#start.value#}}")
    context.send(**{"#start.value#": "Literal {{#url#}} and {{#env.secret#}}"})
    html = context.gateway.send_message.call_args.kwargs["html"]
    assert "{{#url#}}" in html
    assert "{{#env.secret#}}" in html


def test_environment_variables_use_saved_values_and_ignore_request_overrides(context: _Context) -> None:
    context.template("{{#env.name#}}", "{{#start.count#}} / {{#start.tags#}}")
    with context.sessions.begin() as session:
        session.query(Workflow).one().environment_variables = [StringVariable(name="name", value="Saved")]
    inputs: dict[str, JsonValue] = {"#env.name#": "Override", "#start.count#": 3, "#start.tags#": ["A", "B"]}
    context.send(**inputs)
    sent = context.gateway.send_message.call_args.kwargs
    assert sent["subject"] == "Saved"
    assert "3" in sent["html"]
    assert "A" in sent["html"]
    assert "B" in sent["html"]


@pytest.mark.parametrize("centrally_managed", [False, True])
def test_workspace_override_is_used_instead_of_default_binding(
    context: _Context, monkeypatch: pytest.MonkeyPatch, centrally_managed: bool
) -> None:
    if centrally_managed:
        from cryptography.fernet import Fernet

        from core.human_input_v2.im_integration.adapters import factory
        from core.human_input_v2.im_integration.adapters.credentials import SlackCredentials
        from extensions.ext_database import db
        from libs.credential_cipher import BoundCredentialCipher
        from services import deployment_credential_composition
        from services.human_input_v2.im_credential_codec import IMCredentialCodec
        from services.human_input_v2.message_template_test_composition import build_message_template_test_service

        monkeypatch.setattr(dify_config, "DEPLOYMENT_EDITION", DeploymentEdition.ENTERPRISE)
        monkeypatch.setattr(type(db), "engine", property(lambda _: context.sessions.kw["bind"]))
        fernet = Fernet(Fernet.generate_key())
        cipher = create_autospec(BoundCredentialCipher, instance=True)
        cipher.encrypt.side_effect = lambda text: fernet.encrypt(text.encode())
        cipher.decrypt.side_effect = lambda ciphertext: fernet.decrypt(ciphertext).decode()
        monkeypatch.setattr(deployment_credential_composition, "build_deployment_credential_cipher", lambda **_: cipher)
        credentials = SlackCredentials(
            provider=IMProvider.SLACK,
            client_id="client",
            client_secret="secret",
            signing_secret="sign",
            bot_token="xoxb-test",
        )

        def build_adapter(recovered: SlackCredentials) -> IMProviderAdapter:
            assert recovered == credentials
            return context.adapter

        monkeypatch.setattr(factory, "build_im_provider_adapter", build_adapter)
        with context.sessions.begin() as session:
            configured = session.query(HumanInputIMChannel).one()
            configured.owner_key = "deployment"
            configured.encrypted_credentials = IMCredentialCodec(cipher).seal(credentials)
        context.service = build_message_template_test_service(
            tenant_id=_TENANT, account_id=_ACCOUNT, account_email="editor@example.com"
        )

    override_identity_id = "00000000-0000-0000-0000-000000000008"
    with context.sessions.begin() as session:
        identity = HumanInputIMIdentity(
            channel_id=str(_CHANNEL),
            provider_user_id="override-slack-id",
            raw_payload=IMIdentityRawPayload({}),
            last_seen_sync_run_id="00000000-0000-0000-0000-000000000007",
            last_seen_at=_NOW,
        )
        identity.id = override_identity_id
        session.add_all(
            [
                identity,
                HumanInputIMBindingWorkspaceOverride(
                    channel_id=str(_CHANNEL),
                    tenant_id=str(_TENANT),
                    contact_id=_CONTACT,
                    im_identity_id=override_identity_id,
                ),
            ]
        )
    context.send(DebugChannel.SLACK, **{"#start.name#": "Alice"})
    assert context.adapter.messaging.send_text.call_args.args[0] == "override-slack-id"
    with context.sessions() as session:
        delivery = session.query(HumanInputDelivery).one()
        override = session.query(HumanInputIMBindingWorkspaceOverride).one()
        assert isinstance(delivery.target_snapshot, IMUserTargetSnapshot)
        assert delivery.target_snapshot.im_binding_id == override.id


@pytest.mark.parametrize(("subject", "body"), [(" ", "Body"), ("Subject", "\n"), ("<b></b>", "Body")])
def test_blank_rendered_template_is_rejected(context: _Context, subject: str, body: str) -> None:
    context.template(subject, body)
    with pytest.raises(MessageTemplateTestError, match="must not be blank"):
        context.send()
    context.gateway.send_message.assert_not_called()


def test_invalid_im_credentials_are_reported_without_attempting_send(context: _Context) -> None:
    from services.human_input_v2.im_credential_codec import IMCredentialError

    context.adapter_errors.append(IMCredentialError("IM credential configuration is unavailable"))
    with pytest.raises(MessageTemplateTestError, match="credentials"):
        context.send(DebugChannel.SLACK, **{"#start.name#": "Alice"})
    context.adapter.messaging.send_text.assert_not_called()


def test_email_body_empty_after_html_sanitization_is_rejected(context: _Context) -> None:
    context.template("Review", "<b></b>")
    with pytest.raises(MessageTemplateTestError, match="body"):
        context.send()
    context.gateway.send_message.assert_not_called()
