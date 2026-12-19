from uuid import UUID

from flask import Response, request
from flask_restx import Resource
from pydantic import BaseModel, ConfigDict

from controllers.common.audio_response import audio_binary_response, read_audio_upload
from controllers.common.fields import AudioBinaryResponse, AudioTranscriptResponse
from controllers.common.rbac import AgentId, RBACCheck, RBACPermission
from controllers.common.schema import binary_response, query_params_from_model, register_schema_models
from controllers.console import console_ns
from controllers.console.agent.error import AgentNotFoundHTTPError, AgentVersionNotFoundHTTPError
from controllers.console.app.error import (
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
from controllers.console.audio_common import (
    AUDIO_EDIT_ROLES,
    AUDIO_TRANSCRIPT_FILE_PARAM,
    TextToSpeechPayload,
    TextToSpeechVoiceListResponse,
    TextToSpeechVoiceQuery,
    recheck_audio_run,
    studio_audio_errors,
)
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate, validate_payload
from core.base.tts.audio_mime import SUPPORTED_TTS_AUDIO_MIME_TYPES
from enums.agent import AgentConfigDraftType
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext


class AgentAudioTranscriptFormPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_type: AgentConfigDraftType = AgentConfigDraftType.DRAFT


register_schema_models(console_ns, AgentAudioTranscriptFormPayload)

_RUN_AUDIO = (RBACCheck(RBACPermission.AGENT_TEST_AND_RUN, AgentId()),)

_AGENT_AUDIO_TRANSCRIPT_PARAMS = {
    "file": AUDIO_TRANSCRIPT_FILE_PARAM,
    "draft_type": {
        "description": "Agent debug config source",
        "in": "formData",
        "type": "string",
        "enum": [draft_type.value for draft_type in AgentConfigDraftType],
        "default": AgentConfigDraftType.DRAFT.value,
        "required": False,
    },
}


@console_ns.route("/agent/<uuid:agent_id>/audio-to-text")
class AgentChatMessageAudioApi(Resource):
    @error_responses(
        AgentNotFoundHTTPError,
        AgentVersionNotFoundHTTPError,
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
    @console_ns.doc("agent_chat_message_audio_transcript")
    @console_ns.doc(description="Transcribe audio using the current Agent debug configuration")
    @console_ns.doc(
        consumes=["multipart/form-data"],
        params={"agent_id": "Agent ID", **_AGENT_AUDIO_TRANSCRIPT_PARAMS},
    )
    @console_ns.response(
        200,
        "Audio transcription successful",
        console_ns.models[AudioTranscriptResponse.__name__],
    )
    @console_ns.response(400, "Bad request - Speech to text disabled or unsupported audio")
    @console_ns.response(404, "Agent or build draft not found")
    @console_ns.response(413, "Audio file too large")
    @console_account_admission(allowed_roles=AUDIO_EDIT_ROLES, rbac_checks=_RUN_AUDIO)
    def post(self, context: RequestContext, agent_id: UUID) -> dict[str, str]:
        """Transcribe with the admitted Agent's existing runtime and selected draft."""
        payload = validate_payload(AgentAudioTranscriptFormPayload, request.form.to_dict(flat=True))
        upload = read_audio_upload()
        recheck_audio_run(context, _RUN_AUDIO)
        with studio_audio_errors():
            result = application_services().apps.audio.transcribe_agent(
                context,
                agent_id=str(agent_id),
                draft_type=payload.draft_type,
                audio=upload,
            )
            return dump_response(AudioTranscriptResponse, result)


@console_ns.route("/agent/<uuid:agent_id>/text-to-audio")
class AgentChatMessageTextApi(Resource):
    @error_responses(
        AgentNotFoundHTTPError,
        AppUnavailableError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.doc("agent_chat_message_text_to_speech")
    @console_ns.doc(description="Preview an Agent TTS voice or read an Agent chat message")
    @console_ns.doc(params={"agent_id": "Agent ID"})
    @binary_response(console_ns, SUPPORTED_TTS_AUDIO_MIME_TYPES, json_null=True)
    @console_ns.expect(console_ns.models[TextToSpeechPayload.__name__])
    @console_ns.response(
        200, "Generated audio bytes in the provider audio format", console_ns.models[AudioBinaryResponse.__name__]
    )
    @console_ns.response(400, "Invalid text or voice")
    @console_ns.response(403, "Insufficient permissions")
    @console_ns.response(404, "Agent not found")
    @console_account_admission(allowed_roles=AUDIO_EDIT_ROLES, rbac_checks=_RUN_AUDIO)
    @model_validate(TextToSpeechPayload)
    def post(self, req_data: TextToSpeechPayload, context: RequestContext, agent_id: UUID) -> Response | None:
        """Synthesize an owned message or preview text using the existing runtime App."""
        recheck_audio_run(context, _RUN_AUDIO)
        with studio_audio_errors():
            output = application_services().apps.audio.synthesize_agent(context, str(agent_id), req_data.to_request())
            return audio_binary_response(output)


@console_ns.route("/agent/<uuid:agent_id>/text-to-audio/voices")
class AgentTextToSpeechVoicesApi(Resource):
    @error_responses(
        AgentNotFoundHTTPError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.doc("get_agent_text_to_speech_voices")
    @console_ns.doc(description="Get available TTS voices for an Agent and language")
    @console_ns.doc(params={"agent_id": "Agent ID", **query_params_from_model(TextToSpeechVoiceQuery)})
    @console_ns.response(
        200,
        "TTS voices retrieved successfully",
        console_ns.models[TextToSpeechVoiceListResponse.__name__],
    )
    @console_ns.response(400, "Invalid language parameter")
    @console_ns.response(404, "Agent not found")
    @console_account_admission(rbac_checks=[RBACCheck(RBACPermission.AGENT_PREVIEW, AgentId())])
    @model_validate(TextToSpeechVoiceQuery)
    @studio_audio_errors()
    def get(self, req_data: TextToSpeechVoiceQuery, context: RequestContext, agent_id: UUID) -> list[dict[str, object]]:
        """Require an existing runtime App, then discover provider voices without a DB session."""
        voices = application_services().apps.audio.agent_voices(context, str(agent_id), req_data.language)
        return TextToSpeechVoiceListResponse.model_validate(voices).model_dump(mode="json")
