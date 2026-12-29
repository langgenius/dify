from typing import Any, Self

from flask import Response
from flask_restx import Resource
from pydantic import ConfigDict, model_validator

from constants.audio import AUDIO_MIME_TYPES
from controllers.common.audio_errors import AudioErrors, audio_errors
from controllers.common.audio_response import audio_binary_response, read_audio_upload
from controllers.common.controller_schemas import TextToAudioPayload
from controllers.common.fields import AudioBinaryResponse, AudioTranscriptResponse
from controllers.common.schema import binary_response, register_response_schema_models, register_schema_model
from controllers.console.wraps import validate_request
from controllers.service_api import service_api_ns
from controllers.service_api.app.error import (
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
from controllers.service_api.flask_admission import service_api_end_user_admission
from controllers.service_api.schema import expect_with_user, multipart_file_params
from controllers.service_api.wraps import FetchUserArg, WhereisUserArg
from core.base.tts.audio_mime import SUPPORTED_TTS_AUDIO_MIME_TYPES
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from libs.helper import UUIDStr, dump_response
from services.app.audio.contracts import ServiceApiAudioAppRef, SpeechRequest
from services.app.audio.upload import FILE_SIZE_LIMIT, read_audio
from services.app_definition_query_service import ServiceApiAppRecord
from services.auth.api_key_contracts import ServiceApiCredential
from services.entities.message_entities import MessageEndUser
from services.errors.audio import AudioTextRequiredError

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


register_response_schema_models(service_api_ns, AudioBinaryResponse, AudioTranscriptResponse)


_UPLOAD_REQUIREMENTS = (
    f"Supported MIME types are {', '.join(f'`{mime}`' for mime in AUDIO_MIME_TYPES)}. "
    f"The file size limit is `{FILE_SIZE_LIMIT // (1024 * 1024)} MiB`."
)


def _audio_app(
    app: ServiceApiAppRecord, credential: ServiceApiCredential, end_user_id: str, external_user_id: str | None
) -> ServiceApiAudioAppRef:
    """Bind speech requests to the credential and publication checked after parsing."""
    return ServiceApiAudioAppRef(
        app_id=app.app_id,
        tenant_id=app.tenant_id,
        app_mode=app.mode,
        workflow_id=app.workflow_id,
        credential=credential,
        end_user_id=end_user_id,
        external_user_id=external_user_id,
    )


def _read_upload() -> bytes:
    upload = read_audio_upload()
    with audio_errors(_AUDIO_ERRORS):
        return read_audio(upload)


@service_api_ns.route("/audio-to-text")
class AudioApi(Resource):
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
    @service_api_ns.doc(
        summary="Convert Audio to Text",
        description=f"Convert audio to text. {_UPLOAD_REQUIREMENTS}",
        tags=["TTS"],
        responses={
            200: "Successfully converted audio to text.",
            400: (
                "- `app_unavailable` : App unavailable or misconfigured.\n"
                "- `speech_to_text_disabled` : Speech-to-text is disabled for this app.\n"
                "- `provider_not_initialize` : No valid model provider credentials found.\n"
                "- `provider_quota_exceeded` : Hosted model provider quota or credits exhausted.\n"
                "- `model_currently_not_support` : Current model does not support this operation.\n"
                "- `completion_request_error` : Speech recognition request failed."
            ),
            413: "`audio_too_large` : Audio file size exceeded the limit.",
            415: "`unsupported_audio_type` : Audio type is not allowed.",
            500: "`internal_server_error` : Internal server error.",
        },
    )
    @service_api_ns.doc("audio_to_text")
    @service_api_ns.doc(
        consumes=["multipart/form-data"],
        params=multipart_file_params(
            include_user=True,
            file_description=f"Audio file to transcribe. {_UPLOAD_REQUIREMENTS}",
        ),
    )
    @service_api_ns.doc(
        responses={
            200: "Audio successfully transcribed",
            400: "Bad request - no audio or invalid audio",
            401: "Unauthorized - invalid API token",
            413: "Audio file too large",
            415: "Unsupported audio type",
            500: "Internal server error",
        }
    )
    @service_api_ns.response(
        200,
        "Audio successfully transcribed",
        service_api_ns.models[AudioTranscriptResponse.__name__],
    )
    @service_api_end_user_admission(
        fetch_user_arg=FetchUserArg(fetch_from=WhereisUserArg.FORM), parse=_read_upload, build_context=_audio_app
    )
    def post(self, audio: bytes, app: ServiceApiAudioAppRef):
        """Convert audio to text using speech-to-text.

        Accepts an audio file upload and returns the transcribed text.
        """
        with audio_errors(_AUDIO_ERRORS):
            response = application_services().apps.audio.transcript_asr(
                app=app,
                audio=audio,
                end_user=app.end_user_id,
            )
            return dump_response(AudioTranscriptResponse, response)


def _speech_schema(schema: dict[str, Any]) -> None:
    """Expose both input alternatives to JSON Schema and generated clients."""
    fields = schema["properties"]
    schema["anyOf"] = [
        {
            "type": "object",
            "properties": {**fields, "message_id": {"type": "string", "format": "uuid"}},
            "required": ["message_id"],
        },
        {
            "type": "object",
            "properties": {**fields, "text": {"type": "string", "pattern": r".*\S.*"}},
            "required": ["text"],
        },
    ]


class ServiceSpeechPayload(TextToAudioPayload):
    """Reject an empty command before provisioning a Service API identity."""

    model_config = ConfigDict(json_schema_extra=_speech_schema)
    message_id: UUIDStr | None = None

    @model_validator(mode="after")
    def require_content(self) -> Self:
        if not self.message_id and not (self.text and self.text.strip()):
            raise AudioTextRequiredError()
        return self


register_schema_model(service_api_ns, ServiceSpeechPayload)


@service_api_ns.route("/text-to-audio")
class TextApi(Resource):
    @error_responses(
        AppUnavailableError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @service_api_ns.doc(
        summary="Convert Text to Audio",
        description="Convert text to speech.",
        tags=["TTS"],
        responses={
            200: (
                "Returns the generated audio. The `Content-Type` header reflects the provider audio container, "
                "verified from the response bytes when recognizable. The binary response can be AAC, FLAC, MP4, "
                "MP3, Ogg, WAV, or WebM."
            ),
            400: (
                "- `app_unavailable` : App unavailable or misconfigured.\n"
                "- `provider_not_initialize` : No valid model provider credentials found.\n"
                "- `provider_quota_exceeded` : Hosted model provider quota or credits exhausted.\n"
                "- `model_currently_not_support` : Current model does not support this operation.\n"
                "- `completion_request_error` : Text-to-speech request failed."
            ),
            500: "`internal_server_error` : Internal server error.",
        },
    )
    @expect_with_user(service_api_ns, ServiceSpeechPayload)
    @binary_response(service_api_ns, SUPPORTED_TTS_AUDIO_MIME_TYPES, json_null=True)
    @service_api_ns.doc("text_to_audio")
    @service_api_ns.doc(description="Convert text to audio using text-to-speech")
    @service_api_ns.doc(
        responses={
            200: "Text successfully converted to audio",
            400: "Bad request - invalid parameters",
            422: "Supply nonblank text or a valid message UUID.",
            401: "Unauthorized - invalid API token",
            500: "Internal server error",
        }
    )
    @service_api_ns.response(
        200, "Text successfully converted to audio", service_api_ns.models[AudioBinaryResponse.__name__]
    )
    @service_api_end_user_admission(
        fetch_user_arg=FetchUserArg(fetch_from=WhereisUserArg.JSON),
        parse=lambda: validate_request(ServiceSpeechPayload),
        build_context=_audio_app,
    )
    def post(self, payload: ServiceSpeechPayload, app: ServiceApiAudioAppRef) -> Response | None:
        """Convert text to audio using text-to-speech.

        Converts the provided text to audio using the specified voice.
        """
        with audio_errors(_AUDIO_ERRORS):
            output = application_services().apps.audio.transcript_tts(
                app=app,
                actor=MessageEndUser(app.end_user_id),
                request=SpeechRequest(text=payload.text, voice=payload.voice, message_id=payload.message_id),
                end_user=app.external_user_id,
            )
            return audio_binary_response(output)
