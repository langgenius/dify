from collections.abc import Callable
from functools import wraps

from flask import Response
from flask_restx import Resource
from pydantic import field_validator

from controllers.common.audio_errors import AudioErrors, audio_errors
from controllers.common.audio_response import audio_binary_response, read_audio_upload
from controllers.common.controller_schemas import TextToAudioPayload as TextToAudioPayloadBase
from controllers.common.fields import AudioBinaryResponse
from controllers.common.schema import binary_response, register_response_schema_models, register_schema_models
from controllers.console.wraps import model_validate
from controllers.web import web_ns
from controllers.web.error import (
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
from controllers.web.wraps import decode_web_passport, set_web_identity, web_app_access_errors
from core.base.tts.audio_mime import SUPPORTED_TTS_AUDIO_MIME_TYPES
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response, uuid_value
from services.app.audio.contracts import SpeechRequest, WebAudioAppRef
from services.entities.message_entities import MessageEndUser

_AUDIO_ERRORS = AudioErrors(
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


def _admit_audio[R](view: Callable[[WebAudioAppRef, str | None], R]) -> Callable[[], R]:
    @wraps(view)
    def admitted() -> R:
        identity = decode_web_passport()
        app, user = identity.value
        set_web_identity(user)
        ref = WebAudioAppRef(app.id, app.tenant_id, app.mode, identity.app_code, user.id, identity.grant)
        return view(ref, user.external_user_id)

    return admitted


class WebAudioResource(Resource):
    method_decorators = [_admit_audio]


class AudioToTextResponse(ResponseModel):
    text: str


class TextToAudioPayload(TextToAudioPayloadBase):
    @field_validator("message_id")
    @classmethod
    def validate_message_id(cls, value: str | None) -> str | None:
        if value is None:
            return value
        return uuid_value(value)


register_schema_models(web_ns, TextToAudioPayload)
register_response_schema_models(web_ns, AudioToTextResponse, AudioBinaryResponse)


@web_ns.route("/audio-to-text")
class AudioApi(WebAudioResource):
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
    @web_ns.doc("Audio to Text")
    @web_ns.doc(description="Convert audio file to text using speech-to-text service.")
    @web_ns.doc(
        responses={
            200: "Success",
            400: "Bad Request",
            401: "Unauthorized",
            413: "Audio file too large",
            415: "Unsupported audio type",
            500: "Internal Server Error",
        }
    )
    @web_ns.doc(
        consumes=["multipart/form-data"],
        params={
            "file": {"description": "Audio file to transcribe", "in": "formData", "type": "file", "required": True}
        },
    )
    @web_ns.response(200, "Success", web_ns.models[AudioToTextResponse.__name__])
    def post(self, app: WebAudioAppRef, external_user_id: str | None):
        """Convert audio to text"""
        audio = read_audio_upload()
        with audio_errors(_AUDIO_ERRORS), web_app_access_errors():
            response = application_services().apps.audio.transcript_asr(
                app=app,
                audio=audio,
                end_user=external_user_id,
            )
            return dump_response(AudioToTextResponse, response)


@web_ns.route("/text-to-audio")
class TextApi(WebAudioResource):
    @error_responses(
        AppUnavailableError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @web_ns.expect(web_ns.models[TextToAudioPayload.__name__])
    @web_ns.doc("Text to Audio")
    @web_ns.doc(description="Convert text to audio using text-to-speech service.")
    @web_ns.doc(
        responses={
            200: "Success",
            400: "Bad Request",
            401: "Unauthorized",
            500: "Internal Server Error",
        }
    )
    @binary_response(web_ns, SUPPORTED_TTS_AUDIO_MIME_TYPES, json_null=True)
    @web_ns.response(200, "Success", web_ns.models[AudioBinaryResponse.__name__])
    @model_validate(TextToAudioPayload)
    def post(self, payload: TextToAudioPayload, app: WebAudioAppRef, external_user_id: str | None) -> Response | None:
        """Convert text to audio"""
        with audio_errors(_AUDIO_ERRORS), web_app_access_errors():
            output = application_services().apps.audio.transcript_tts(
                app=app,
                actor=MessageEndUser(app.end_user_id, is_web_app=True),
                request=SpeechRequest(text=payload.text, voice=payload.voice, message_id=payload.message_id),
                end_user=external_user_id,
            )
            return audio_binary_response(output)
