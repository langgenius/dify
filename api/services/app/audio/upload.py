"""Validate an admitted speech upload before sending bytes to the provider."""

from io import BytesIO

from constants.audio import AUDIO_MIME_TYPES
from services.app.audio.contracts import AudioUpload
from services.errors.audio import (
    AudioTooLargeServiceError,
    NoAudioUploadedServiceError,
    UnsupportedAudioTypeServiceError,
)

FILE_SIZE_LIMIT = 30 * 1024 * 1024
_ASR_MIME_TYPE_ALIASES = {
    "audio/wave": "audio/wav",
    "audio/vnd.wave": "audio/wav",
}


def read_audio(audio: AudioUpload | None) -> bytes:
    """Read at most the limit plus one byte, tolerating short reads until EOF."""
    if audio is None:
        raise NoAudioUploadedServiceError()
    normalized_mime = audio.mime_type.split(";", 1)[0].strip().lower()
    mimetype = _ASR_MIME_TYPE_ALIASES.get(normalized_mime, normalized_mime)
    if mimetype not in AUDIO_MIME_TYPES:
        raise UnsupportedAudioTypeServiceError()
    remaining = FILE_SIZE_LIMIT + 1
    buffer = BytesIO()
    while remaining > 0 and (chunk := audio.stream.read(remaining)):
        remaining -= len(chunk)
        if remaining <= 0:
            raise AudioTooLargeServiceError("Audio size larger than 30 mb")
        buffer.write(chunk)
    if not buffer.tell():
        raise NoAudioUploadedServiceError()
    return buffer.getvalue()
