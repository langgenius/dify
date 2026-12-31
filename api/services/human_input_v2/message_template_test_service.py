"""Discover test channels and send a saved draft template only to its authenticated editor."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from pydantic import JsonValue, ValidationError
from python_http_client.exceptions import HTTPError
from resend.exceptions import ResendError
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.human_input_v2.entities import DebugChannel
from core.human_input_v2.im_integration.adapters.entities import MessageSendingError, ProviderUserId
from core.human_input_v2.im_integration.adapters.protocols import IMProviderAdapter
from core.human_input_v2.shared.values import AccountId, DeploymentScope, DirectoryScope, IMBindingId, TenantId
from core.workflow.human_input_adapter import EmailDeliveryConfig
from core.workflow.nodes.human_input_v2.entities import HumanInputNodeData, MessageTemplateConfig
from extensions.ext_mail import mail
from graphon.runtime import VariablePool
from graphon.runtime.runtime_state_protocol import ReadOnlyVariablePool
from graphon.variables.template_resolution import VARIABLE_PATTERN, convert_template
from models.workflow import NodeNotFoundError, Workflow, WorkflowDataError
from repositories.human_input_v2.delivery_repository import EmailTargetSnapshot, IMMessageType, IMUserTargetSnapshot
from repositories.human_input_v2.email_channel.ports import (
    EmailChannelRepository,
    EmailProviderOperationError,
    EmailProviderValidationError,
)
from repositories.human_input_v2.im_channel_repository import IMChannel
from repositories.human_input_v2.sqlalchemy_contact_repository import SQLAlchemyContactRepository
from repositories.human_input_v2.sqlalchemy_im_binding_repository import SQLAlchemyIMBindingRepository
from repositories.human_input_v2.sqlalchemy_im_identity_repository import SQLAlchemyIMIdentityRepository
from services.feature_service import FeatureService
from services.human_input_v2.email_client import EmailClient, build_email_client
from services.human_input_v2.form_service import HumanInputDeliveryTestFormService, HumanInputTestFormError
from services.human_input_v2.im_channel_runtime import read_current_im_channel, workspace_runtime_im_scope
from services.human_input_v2.im_credential_codec import IMCredentialError


class MessageTemplateTestError(Exception):
    """A safe, actionable error returned to the editor without sending."""


class MessageTemplateSendError(MessageTemplateTestError):
    """The selected provider did not confirm acceptance of the test message."""


@dataclass(frozen=True, slots=True)
class _RenderedTemplate:
    subject: str = field(repr=False)
    body: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class _EmailDestination:
    client: EmailClient
    target: EmailTargetSnapshot


@dataclass(frozen=True, slots=True)
class _IMDestination:
    adapter: IMProviderAdapter
    user_id: ProviderUserId
    target: IMUserTargetSnapshot


class MessageTemplateTestService:
    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        tenant_id: TenantId,
        account_id: AccountId,
        account_email: str,
        email_repository_factory: Callable[[Session], EmailChannelRepository],
        im_adapter_factory: Callable[[IMChannel], IMProviderAdapter],
        form_service: HumanInputDeliveryTestFormService,
    ) -> None:
        self._sessions = session_factory
        self._tenant_id = tenant_id
        self._account_id = account_id
        self._account_email = account_email
        self._email_repositories = email_repository_factory
        self._im_adapter_factory = im_adapter_factory
        self._forms = form_service

    def list_channels(self, *, session: Session | None = None) -> tuple[DebugChannel, ...]:
        """Read the admitted workspace's test channels using the deployment's channel ownership.

        Enterprise uses its deployment IM channel and initialized global mail client;
        Cloud uses workspace IM and tenant Email, and Community uses workspace IM.
        Return identifiers only. No credentials are decrypted, providers contacted,
        or configuration changed; storage failures propagate to the caller.

        When the caller already owns a request session, discovery reads through it
        instead of opening a second concurrent session.
        """
        owner_scope = workspace_runtime_im_scope(self._tenant_id)
        if session is not None:
            return self._list_channels_with_session(session=session, owner_scope=owner_scope)
        with self._sessions() as owned_session:
            return self._list_channels_with_session(session=owned_session, owner_scope=owner_scope)

    def _list_channels_with_session(self, *, session: Session, owner_scope: DirectoryScope) -> tuple[DebugChannel, ...]:
        im_channel = read_current_im_channel(session, owner_scope)
        email_available = (
            mail.is_inited()
            if isinstance(owner_scope, DeploymentScope)
            else FeatureService.use_tenant_scoped_email_config()
            and self._email_repositories(session).load(self._tenant_id) is not None
        )
        channels: list[DebugChannel] = []
        if email_available:
            channels.append(DebugChannel.EMAIL)
        if im_channel is not None:
            channels.append(DebugChannel(im_channel.provider.value))
        return tuple(channels)

    def send_test(
        self,
        *,
        app_id: str,
        node_id: str,
        channel: DebugChannel,
        inputs: Mapping[str, JsonValue],
    ) -> None:
        """Send the saved draft and its test-form link through the editor's selected channel."""
        node, pool = self._load_draft(app_id, node_id, inputs)
        preview = self._render(node.message_template, pool, EmailDeliveryConfig.URL_PLACEHOLDER)
        destination = self._resolve_destination(channel, preview)
        try:
            request_url = self._forms.create_form(
                app_id=app_id,
                node_id=node_id,
                node_data=node,
                variable_pool=pool,
                target=destination.target,
            )
            template = self._render(node.message_template, pool, request_url)
            match destination:
                case _EmailDestination(client, _):
                    self._send_email(client, template)
                case _IMDestination(adapter, user_id, _):
                    result = adapter.messaging.send_text(user_id, template.body, subject=template.subject)
                    if isinstance(result, MessageSendingError):
                        raise MessageTemplateSendError("The IM provider did not accept the test message.")
        except HumanInputTestFormError as exc:
            raise MessageTemplateTestError(str(exc)) from exc
        finally:
            if isinstance(destination, _IMDestination):
                destination.adapter.close()

    def _load_draft(
        self, app_id: str, node_id: str, inputs: Mapping[str, JsonValue]
    ) -> tuple[HumanInputNodeData, VariablePool]:
        with self._sessions() as session:
            workflow = session.scalar(
                select(Workflow).where(
                    Workflow.tenant_id == str(self._tenant_id),
                    Workflow.app_id == app_id,
                    Workflow.version == Workflow.VERSION_DRAFT,
                )
            )
            if workflow is None:
                raise MessageTemplateTestError("Workflow draft was not found.")
            try:
                node_config = workflow.get_node_config_by_id(node_id)
                node = HumanInputNodeData.model_validate(node_config["data"], from_attributes=True)
            except (NodeNotFoundError, WorkflowDataError, ValidationError):
                raise MessageTemplateTestError(
                    "A Human Input v2 node with a valid message template is required."
                ) from None
            pool = VariablePool.from_bootstrap(environment_variables=workflow.environment_variables)

        template = node.message_template
        for match in VARIABLE_PATTERN.finditer(f"{template.subject}\n{template.body}"):
            reference = match.group(1)
            selector = reference.split(".")
            # Environment values come from the saved workflow, never request overrides.
            if selector[0] != "env":
                key = f"#{reference}#"
                if key not in inputs:
                    raise MessageTemplateTestError(f"A test value is required for {reference}.")
                pool.add(selector, inputs[key])
            if pool.get(selector) is None:
                raise MessageTemplateTestError(f"The template variable {reference} is unavailable.")

        return node, pool

    @staticmethod
    def _render(template: MessageTemplateConfig, pool: ReadOnlyVariablePool, request_url: str) -> _RenderedTemplate:
        # Substitute the reserved URL before variables so input values remain literal.
        subject = convert_template(pool, template.subject.replace("{{#url#}}", request_url)).text
        body = convert_template(pool, template.body.replace("{{#url#}}", request_url)).text
        subject = EmailDeliveryConfig.sanitize_subject(subject)
        if not subject.strip() or not body.strip():
            raise MessageTemplateTestError("Message subject and body must not be blank.")
        return _RenderedTemplate(subject, body)

    def _resolve_destination(
        self, channel: DebugChannel, preview: _RenderedTemplate
    ) -> _EmailDestination | _IMDestination:
        """Resolve the editor's selected channel or fail before creating a test form."""
        if channel is DebugChannel.EMAIL:
            if not EmailDeliveryConfig.render_markdown_body(preview.body).strip():
                raise MessageTemplateTestError("The rendered email body must not be blank.")
            client = build_email_client(tenant_id=self._tenant_id, session_factory=self._sessions)
            if client is None:
                raise MessageTemplateTestError("Email delivery must be configured to send a test message.")
            if not self._account_email:
                raise MessageTemplateTestError("The current editor has no email address.")
            return _EmailDestination(client, EmailTargetSnapshot(email_address=self._account_email))

        im_channel, binding_id, user_id = self._load_im_destination(channel)
        try:
            adapter = self._im_adapter_factory(im_channel)
        except IMCredentialError:
            raise MessageTemplateTestError("The selected IM channel's credentials are unavailable.") from None
        return _IMDestination(
            adapter,
            user_id,
            IMUserTargetSnapshot(
                im_provider=im_channel.provider,
                im_tenant_id=im_channel.provider_tenant_id,
                im_provider_user_id=user_id,
                im_binding_id=binding_id,
                message_type=IMMessageType.LINK,
            ),
        )

    def _send_email(self, client: EmailClient, template: _RenderedTemplate) -> None:
        """Send the rendered template only to the editor, keeping provider failures out of the response."""
        html = EmailDeliveryConfig.render_markdown_body(template.body)
        try:
            client.send(to=self._account_email, subject=template.subject, html=html)
        except (EmailProviderOperationError, EmailProviderValidationError, ResendError, HTTPError, OSError, ValueError):
            raise MessageTemplateSendError("The Email provider did not accept the test message.") from None

    def _load_im_destination(self, channel: DebugChannel) -> tuple[IMChannel, IMBindingId, ProviderUserId]:
        """Read the current owner's IM Channel and the editor's effective workspace binding."""
        owner_scope = workspace_runtime_im_scope(self._tenant_id)
        with self._sessions() as session:
            im_channel = read_current_im_channel(session, owner_scope)
            if im_channel is None or im_channel.provider.value != channel.value:
                raise MessageTemplateTestError("The selected IM channel is not configured in this workspace.")
            contact = SQLAlchemyContactRepository(session).get_contact_by_account_id(self._tenant_id, self._account_id)
            if contact is None:
                raise MessageTemplateTestError("The current editor has no available Contact in this workspace.")
            binding = SQLAlchemyIMBindingRepository(session, im_channel.id).get_effective(self._tenant_id, contact.id)
            if binding is None:
                raise MessageTemplateTestError("The current editor has no binding for the selected IM channel.")
            identity = SQLAlchemyIMIdentityRepository(session, im_channel.id).get(binding.identity_id)
            if identity is None:
                raise MessageTemplateTestError("The current editor's IM identity is no longer available.")
            return im_channel, binding.id, ProviderUserId(identity.provider_user_id)
