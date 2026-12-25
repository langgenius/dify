from uuid import UUID

from flask import Response
from flask_restx import Resource

from controllers.common.audio_response import audio_binary_response, read_audio_upload
from controllers.common.fields import AudioBinaryResponse, AudioTranscriptResponse
from controllers.common.rbac import AgentBehindApp, PlainApp, RBACCheck, RBACPermission
from controllers.common.schema import binary_response, query_params_from_model
from controllers.console import console_ns
from controllers.console.agent.error import AgentVersionNotFoundHTTPError
from controllers.console.app.error import (
    AppNotFoundError,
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
from controllers.console.wraps import validate_request, workflow_point_and_talk_required
from core.base.tts.audio_mime import SUPPORTED_TTS_AUDIO_MIME_TYPES
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.app.audio.upload import read_audio

_RUN_AUDIO = (
    RBACCheck(RBACPermission.APP_TEST_AND_RUN, PlainApp()),
    RBACCheck(RBACPermission.AGENT_TEST_AND_RUN, AgentBehindApp()),
)
_EDIT_WORKFLOW = (RBACCheck(RBACPermission.APP_EDIT, PlainApp()),)


@console_ns.route("/apps/<uuid:app_id>/workflow-dictation")
class WorkflowDictationApi(Resource):
    """Editor dictation uses workspace ASR independently of published app features."""

    @error_responses(
        AppNotFoundError,
        AudioTooLargeError,
        NoAudioUploadedError,
        UnsupportedAudioTypeError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
    )
    @console_ns.doc(
        "transcribe_workflow_instruction",
        consumes=["multipart/form-data"],
        params={"file": AUDIO_TRANSCRIPT_FILE_PARAM},
    )
    @console_ns.response(200, "Transcribed instruction", console_ns.models[AudioTranscriptResponse.__name__])
    @workflow_point_and_talk_required
    @console_account_admission(allowed_roles=AUDIO_EDIT_ROLES, rbac_checks=_EDIT_WORKFLOW)
    def post(self, context: RequestContext, app_id: UUID) -> dict[str, str]:
        audio = application_services().apps.audio
        with studio_audio_errors():
            app = audio.admit_dictation(context, str(app_id))
        upload = read_audio_upload()
        with studio_audio_errors():
            content = read_audio(upload)
        recheck_audio_run(context, _EDIT_WORKFLOW)
        with studio_audio_errors():
            result = audio.dictate(context, app, content)
            return dump_response(AudioTranscriptResponse, result)


@console_ns.route("/apps/<uuid:app_id>/audio-to-text")
class ChatMessageAudioApi(Resource):
    @error_responses(
        AppNotFoundError,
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
    @console_ns.doc("chat_message_audio_transcript")
    @console_ns.doc(description="Transcript audio to text for chat messages")
    @console_ns.doc(
        consumes=["multipart/form-data"],
        params={"app_id": "App ID", "file": AUDIO_TRANSCRIPT_FILE_PARAM},
    )
    @console_ns.response(
        200,
        "Audio transcription successful",
        console_ns.models[AudioTranscriptResponse.__name__],
    )
    @console_ns.response(400, "Bad request - No audio uploaded or unsupported type")
    @console_ns.response(413, "Audio file too large")
    @console_account_admission(allowed_roles=AUDIO_EDIT_ROLES, rbac_checks=_RUN_AUDIO)
    def post(self, context: RequestContext, app_id: UUID) -> dict[str, str]:
        """Require a usable chat App before reading the upload and recheck access before transcription."""
        audio = application_services().apps.audio
        with studio_audio_errors():
            app = audio.admit_transcription(context, str(app_id))
        upload = read_audio_upload()
        with studio_audio_errors():
            content = read_audio(upload)
        recheck_audio_run(context, _RUN_AUDIO)
        with studio_audio_errors():
            result = audio.transcribe(context, app, content)
            return dump_response(AudioTranscriptResponse, result)


@console_ns.route("/apps/<uuid:app_id>/text-to-audio")
class ChatMessageTextApi(Resource):
    @error_responses(
        AppNotFoundError,
        AppUnavailableError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.doc("chat_message_text_to_speech")
    @console_ns.doc(description="Convert text to speech for chat messages")
    @console_ns.doc(params={"app_id": "App ID"})
    @console_ns.expect(console_ns.models[TextToSpeechPayload.__name__])
    @binary_response(console_ns, SUPPORTED_TTS_AUDIO_MIME_TYPES, json_null=True)
    @console_ns.response(200, "Text to speech conversion successful", console_ns.models[AudioBinaryResponse.__name__])
    @console_ns.response(400, "Bad request - Invalid parameters")
    @console_account_admission(allowed_roles=AUDIO_EDIT_ROLES, rbac_checks=_RUN_AUDIO)
    def post(self, context: RequestContext, app_id: UUID) -> Response | None:
        """Serialize provider audio or the existing null response for an unavailable message."""
        audio = application_services().apps.audio
        with studio_audio_errors():
            app = audio.admit_app(context, str(app_id))
        payload = validate_request(TextToSpeechPayload)
        recheck_audio_run(context, _RUN_AUDIO)
        with studio_audio_errors():
            output = audio.synthesize(context, app, payload.to_request())
            return audio_binary_response(output)


@console_ns.route("/apps/<uuid:app_id>/text-to-audio/voices")
class TextModesApi(Resource):
    @error_responses(
        AppNotFoundError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.doc("get_text_to_speech_voices")
    @console_ns.doc(description="Get available TTS voices for a specific language")
    @console_ns.doc(params={"app_id": "App ID", **query_params_from_model(TextToSpeechVoiceQuery)})
    @console_ns.response(
        200,
        "TTS voices retrieved successfully",
        console_ns.models[TextToSpeechVoiceListResponse.__name__],
    )
    @console_ns.response(400, "Invalid language parameter")
    @console_account_admission(
        rbac_checks=[
            RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),
            RBACCheck(RBACPermission.AGENT_PREVIEW, AgentBehindApp()),
        ]
    )
    def get(self, context: RequestContext, app_id: UUID) -> list[dict[str, object]]:
        """List available voices for a visible App and requested language."""
        audio = application_services().apps.audio
        with studio_audio_errors():
            app = audio.admit_app(context, str(app_id))
        query = validate_request(TextToSpeechVoiceQuery)
        with studio_audio_errors():
            voices = audio.voices(app, query.language)
            return TextToSpeechVoiceListResponse.model_validate(voices).model_dump(mode="json")
