"""Shared Console audio request, response and error contracts."""

from collections.abc import Generator, Sequence
from contextlib import contextmanager

from pydantic import BaseModel, Field, RootModel

from configs import dify_config
from controllers.common.audio_errors import AudioErrors, audio_errors
from controllers.common.errors import ForbiddenError, UnauthorizedError
from controllers.common.fields import AudioBinaryResponse, AudioTranscriptResponse
from controllers.common.rbac import RBACCheck, enforce_rbac_checks
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.agent.error import AgentNotFoundHTTPError, AgentVersionNotFoundHTTPError
from controllers.console.app.error import (
    AppNotFoundError,
    AppQuotaDisabledError,
    AppUnavailableError,
    AudioTooLargeError,
    CompletionRequestError,
    NoAudioUploadedError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
    SpeechToTextDisabledError,
    UnsupportedAudioTypeError,
)
from domain.app_quota import ResourceKind
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from machinery.context import RequestContext
from services.account_errors import AccountNotFoundError
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.agent_config_contracts import AgentConfigVersionMissingError
from services.agent.errors import AgentQuotaDisabledError
from services.app.audio.contracts import SpeechRequest
from services.errors.app import ConsoleAppNotFoundError, ConsoleResourceQuotaDisabledError

CONSOLE_AUDIO_ERRORS = AudioErrors(
    AppUnavailableError,
    NoAudioUploadedError,
    AudioTooLargeError,
    UnsupportedAudioTypeError,
    SpeechToTextDisabledError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
    ProviderModelCurrentlyNotSupportError,
    CompletionRequestError,
)


AUDIO_EDIT_ROLES = frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR})


class TextToSpeechPayload(BaseModel):
    message_id: str | None = Field(default=None, description="Message ID")
    text: str = Field(..., description="Text to convert")
    voice: str | None = Field(default=None, description="Voice name")
    streaming: bool | None = Field(default=None, description="Whether to stream audio")

    def to_request(self) -> SpeechRequest:
        """Keep the compatibility streaming flag out of the provider contract."""
        return SpeechRequest(text=self.text, voice=self.voice, message_id=self.message_id)


class TextToSpeechVoiceQuery(BaseModel):
    language: str = Field(..., description="Language code")


class TextToSpeechVoiceResponse(ResponseModel):
    # see api/core/plugin/impl/model.py
    name: str = Field(description="Voice display name")
    value: str = Field(description="Voice identifier")


class TextToSpeechVoiceListResponse(RootModel[list[TextToSpeechVoiceResponse]]):
    root: list[TextToSpeechVoiceResponse] = Field(description="Available voices")


register_schema_models(console_ns, TextToSpeechPayload, TextToSpeechVoiceQuery)
register_response_schema_models(
    console_ns,
    AudioBinaryResponse,
    AudioTranscriptResponse,
    TextToSpeechVoiceResponse,
    TextToSpeechVoiceListResponse,
)

AUDIO_TRANSCRIPT_FILE_PARAM = {
    "description": "MP3 audio to transcribe",
    "in": "formData",
    "type": "file",
    "required": True,
}


def recheck_audio_run(context: RequestContext, checks: Sequence[RBACCheck]) -> None:
    """After parsing, require a live editor or a live member with the current run permission for this route."""
    try:
        role = application_services().workspaces.members.require_active_role(
            context.active_workspace_id, context.account_id
        )
    except AccountNotFoundError:
        raise UnauthorizedError() from None
    if not dify_config.RBAC_ENABLED and role not in AUDIO_EDIT_ROLES:
        raise ForbiddenError()
    enforce_rbac_checks(tenant_id=context.active_workspace_id, account_id=context.account_id, checks=checks)


@contextmanager
def studio_audio_errors() -> Generator[None]:
    """Translate Studio App and Agent lookup failures only during audio operations."""
    with audio_errors(CONSOLE_AUDIO_ERRORS):
        try:
            yield
        except ConsoleResourceQuotaDisabledError as exc:
            if exc.resource_type == ResourceKind.ROSTER_AGENT:
                raise AgentQuotaDisabledError() from exc
            raise AppQuotaDisabledError() from exc
        except ConsoleAppNotFoundError as exc:
            raise AppNotFoundError(str(exc) or None) from exc
        except AgentAppNotFoundError as exc:
            raise AgentNotFoundHTTPError() from exc
        except AgentConfigVersionMissingError as exc:
            raise AgentVersionNotFoundHTTPError() from exc
