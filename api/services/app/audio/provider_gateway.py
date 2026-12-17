"""Invoke the existing model runtime using plain audio values.

Audio configuration reads finish before this boundary. Model credential lookup
remains owned by the model runtime.
"""

import io
from collections.abc import Generator, Iterable
from contextlib import contextmanager

from core.app.entities.app_invoke_entities import get_credit_usage_app_type
from core.base.tts.audio_mime import get_model_audio_mime_type
from core.credit_usage import CreditUsageCreatedBy
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from core.model_manager import ModelManager
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.errors.invoke import InvokeError
from services.app.audio.contracts import AudioAppRef, AudioOutput, AudioVoice
from services.errors.audio import AudioProviderError, AudioVoiceUnavailableError


@contextmanager
def _provider_errors() -> Generator[None]:
    """The plugin client can wrap internal failures in a bare ValueError."""
    try:
        yield
    except (
        AudioVoiceUnavailableError,
        InvokeError,
        ModelCurrentlyNotSupportError,
        ProviderTokenNotInitError,
        QuotaExceededError,
    ):
        raise
    except Exception:
        raise AudioProviderError() from None


def _audio_chunks(chunks: Iterable[bytes]) -> Generator[bytes]:
    """Streaming continues after HTTP error mapping ends. Discard upstream diagnostics."""
    try:
        yield from chunks
    except InvokeError:
        raise InvokeError() from None
    except Exception:
        raise AudioProviderError() from None


@_provider_errors()
def speech_to_text(*, app: AudioAppRef, content: bytes, end_user: str | None) -> str:
    model_manager = ModelManager.for_tenant(
        tenant_id=app.tenant_id,
        user_id=end_user,
        request_metadata={
            "app_type": get_credit_usage_app_type(app.app_mode),
            "created_by": CreditUsageCreatedBy.AUDIO,
        },
    )
    model_instance = model_manager.get_default_model_instance(tenant_id=app.tenant_id, model_type=ModelType.SPEECH2TEXT)
    buffer = io.BytesIO(content)
    buffer.name = "temp.mp3"
    return model_instance.invoke_speech2text(file=buffer)


@_provider_errors()
def text_to_speech(*, app: AudioAppRef, text: str, voice: str | None, end_user: str | None) -> AudioOutput:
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
        data=_audio_chunks(model_instance.invoke_tts(content_text=text, voice=voice)),
        mime_type=get_model_audio_mime_type(model_instance),
    )


@_provider_errors()
def get_voices(*, tenant_id: str, language: str) -> list[AudioVoice]:
    model_manager = ModelManager.for_tenant(
        tenant_id=tenant_id,
        request_metadata={"created_by": CreditUsageCreatedBy.AUDIO},
    )
    model_instance = model_manager.get_default_model_instance(tenant_id=tenant_id, model_type=ModelType.TTS)
    return [AudioVoice(name=v["name"], value=v["value"]) for v in model_instance.get_tts_voices(language)]
