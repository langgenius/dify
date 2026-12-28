"""Installed-app audio admission, error translation, and response serialization."""

from http import HTTPStatus

from flask import Response
from flask_restx import Resource

from controllers.common.audio_errors import audio_errors
from controllers.common.audio_response import audio_binary_response, read_audio_upload
from controllers.common.controller_schemas import TextToAudioPayload
from controllers.common.fields import AudioBinaryResponse, AudioTranscriptResponse
from controllers.common.schema import binary_response, register_response_schema_models, register_schema_model
from controllers.console import console_ns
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
from controllers.console.audio_common import CONSOLE_AUDIO_ERRORS
from controllers.console.explore.installed_app_admission import get_installed_app, installed_app_access_errors
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate
from core.base.tts.audio_mime import SUPPORTED_TTS_AUDIO_MIME_TYPES
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.app.audio.contracts import InstalledAudioAppRef, SpeechRequest
from services.entities.message_entities import MessageAccount
from services.installed_app_access_service import InstalledAppRef

register_schema_model(console_ns, TextToAudioPayload)
register_response_schema_models(console_ns, AudioBinaryResponse, AudioTranscriptResponse)


def _audio_ref(installation: InstalledAppRef, account_id: str) -> InstalledAudioAppRef:
    return InstalledAudioAppRef(
        app_id=installation.app_id,
        tenant_id=installation.app_owner_tenant_id,
        app_mode=installation.app_mode,
        installation_id=installation.id,
        installing_tenant_id=installation.tenant_id,
        account_id=account_id,
    )


@console_ns.route(
    "/installed-apps/<uuid:installed_app_id>/audio-to-text",
    endpoint="installed_app_audio",
)
class ChatAudioApi(Resource):
    @error_responses(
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
    @console_ns.doc(
        consumes=["multipart/form-data"],
        params={
            "file": {"description": "Audio file to transcribe", "in": "formData", "type": "file", "required": True}
        },
    )
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AudioTranscriptResponse.__name__])
    @console_account_admission()
    @get_installed_app
    def post(self, request_context: RequestContext, installed_app: InstalledAppRef) -> dict[str, object]:
        # Let Flask handle multipart parsing errors before mapping audio operation failures.
        audio = read_audio_upload()
        with audio_errors(CONSOLE_AUDIO_ERRORS), installed_app_access_errors(request_context, installed_app.id):
            transcript = application_services().apps.audio.transcript_asr(
                app=_audio_ref(installed_app, request_context.account_id),
                audio=audio,
            )
            return dump_response(AudioTranscriptResponse, transcript)


@console_ns.route(
    "/installed-apps/<uuid:installed_app_id>/text-to-audio",
    endpoint="installed_app_text",
)
class ChatTextApi(Resource):
    @error_responses(
        AppUnavailableError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.expect(console_ns.models[TextToAudioPayload.__name__])
    @binary_response(console_ns, SUPPORTED_TTS_AUDIO_MIME_TYPES, json_null=True)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AudioBinaryResponse.__name__])
    @console_account_admission()
    @get_installed_app
    @model_validate(TextToAudioPayload)
    def post(
        self, payload: TextToAudioPayload, request_context: RequestContext, installed_app: InstalledAppRef
    ) -> Response | None:
        with audio_errors(CONSOLE_AUDIO_ERRORS), installed_app_access_errors(request_context, installed_app.id):
            output = application_services().apps.audio.transcript_tts(
                app=_audio_ref(installed_app, request_context.account_id),
                actor=MessageAccount(request_context.account_id),
                request=SpeechRequest(text=payload.text, voice=payload.voice, message_id=payload.message_id),
            )
            return audio_binary_response(output)
