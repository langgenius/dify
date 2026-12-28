"""Invoke the existing model runtime using plain audio values.

Audio configuration reads finish before this boundary. Model credential lookup
remains owned by the model runtime.
"""

import io
import logging
from collections.abc import Generator, Iterable
from contextlib import contextmanager

from core.app.entities.app_invoke_entities import get_credit_usage_app_type
from core.base.tts.audio_mime import get_model_audio_mime_type
from core.credit_usage import CreditUsageCreatedBy
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from core.logging.context import get_request_id
from core.model_manager import ModelManager
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.errors.invoke import InvokeError
from services.app.audio.contracts import AudioAppRef, AudioOutput, AudioVoice
from services.errors.audio import AudioProviderError, AudioVoiceUnavailableError

logger = logging.getLogger(__name__)


def _log_failure(exc: Exception, *, stage: str, tenant_id: str, app_id: str | None, request_id: str) -> None:
    """Log only identifiers and exception types, even when a plugin wraps its diagnostic in a ValueError."""
    attributes = {
        "stage": stage,
        "error_type": type(exc).__name__,
        "tenant_id": tenant_id,
        "request_id": request_id,
    }
    if app_id is not None:
        attributes["app_id"] = app_id
    if exc.__cause__ is not None:
        attributes["cause_type"] = type(exc.__cause__).__name__
    logger.error("Audio provider failed %s", attributes, extra={"attributes": attributes})


@contextmanager
def _provider_errors(stage: str, *, tenant_id: str, app_id: str | None = None) -> Generator[None]:
    """Voice discovery can run with only a tenant. Preserve known HTTP error mappings."""
    try:
        yield
    except (AudioVoiceUnavailableError, ModelCurrentlyNotSupportError, QuotaExceededError):
        raise
    except Exception as exc:
        _log_failure(exc, stage=stage, tenant_id=tenant_id, app_id=app_id, request_id=get_request_id())
        if isinstance(exc, (InvokeError, ProviderTokenNotInitError)):
            raise
        raise AudioProviderError() from None


def _audio_chunks(chunks: Iterable[bytes], *, app: AudioAppRef, request_id: str) -> Generator[bytes]:
    """Report stream failures even after the request's HTTP error mapping has ended."""
    try:
        yield from chunks
    except Exception as exc:
        _log_failure(exc, stage="tts_stream", tenant_id=app.tenant_id, app_id=app.app_id, request_id=request_id)
        if isinstance(exc, InvokeError):
            raise InvokeError() from None
        raise AudioProviderError() from None


def speech_to_text(*, app: AudioAppRef, content: bytes, end_user: str | None) -> str:
    with _provider_errors("speech_to_text", tenant_id=app.tenant_id, app_id=app.app_id):
        model_manager = ModelManager.for_tenant(
            tenant_id=app.tenant_id,
            user_id=end_user,
            request_metadata={
                "app_type": get_credit_usage_app_type(app.app_mode),
                "created_by": CreditUsageCreatedBy.AUDIO,
            },
        )
        model_instance = model_manager.get_default_model_instance(
            tenant_id=app.tenant_id, model_type=ModelType.SPEECH2TEXT
        )
        buffer = io.BytesIO(content)
        buffer.name = "temp.mp3"
        return model_instance.invoke_speech2text(file=buffer)


def text_to_speech(*, app: AudioAppRef, text: str, voice: str | None, end_user: str | None) -> AudioOutput:
    with _provider_errors("text_to_speech", tenant_id=app.tenant_id, app_id=app.app_id):
        model_manager = ModelManager.for_tenant(
            tenant_id=app.tenant_id,
            user_id=end_user,
            request_metadata={
                "app_type": get_credit_usage_app_type(app.app_mode),
                "created_by": CreditUsageCreatedBy.AUDIO,
            },
        )
        model_instance = model_manager.get_default_model_instance(tenant_id=app.tenant_id, model_type=ModelType.TTS)
        if not voice:
            voices = model_instance.get_tts_voices()
            if not voices or not (voice := voices[0].get("value")):
                raise AudioVoiceUnavailableError()
        return AudioOutput(
            data=_audio_chunks(
                model_instance.invoke_tts(content_text=text, voice=voice), app=app, request_id=get_request_id()
            ),
            mime_type=get_model_audio_mime_type(model_instance),
        )


def get_voices(*, tenant_id: str, language: str) -> list[AudioVoice]:
    with _provider_errors("get_voices", tenant_id=tenant_id):
        model_manager = ModelManager.for_tenant(
            tenant_id=tenant_id,
            request_metadata={"created_by": CreditUsageCreatedBy.AUDIO},
        )
        model_instance = model_manager.get_default_model_instance(tenant_id=tenant_id, model_type=ModelType.TTS)
        return [AudioVoice(name=v["name"], value=v["value"]) for v in model_instance.get_tts_voices(language)]
