from io import BytesIO
from typing import override

import pytest

from services.app.audio import upload as audio_upload
from services.app.audio.contracts import AudioUpload
from services.errors.audio import AudioTooLargeServiceError, UnsupportedAudioTypeServiceError


@pytest.mark.parametrize("size", [0, 7, 8, 100])
def test_upload_bounds_each_read_and_handles_short_reads(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    monkeypatch.setattr(audio_upload, "FILE_SIZE_LIMIT", 7)

    class ShortStream(BytesIO):
        @override
        def read(self, size: int | None = -1) -> bytes:
            assert size is not None
            assert 0 < size <= 8 - self.tell()
            return super().read(min(3, size))

    stream = ShortStream(b"x" * size)
    upload = AudioUpload(stream, "audio/x-m4a")
    if not size:
        with pytest.raises(audio_upload.NoAudioUploadedServiceError):
            audio_upload.read_audio(upload)
    elif size > 7:
        with pytest.raises(AudioTooLargeServiceError):
            audio_upload.read_audio(upload)
        assert stream.tell() == 8
    else:
        assert audio_upload.read_audio(upload) == b"x" * size


def test_invalid_mime_leaves_stream_unread() -> None:
    stream = BytesIO(b"audio")
    with pytest.raises(UnsupportedAudioTypeServiceError):
        audio_upload.read_audio(AudioUpload(stream, "video/mp4"))
    assert stream.tell() == 0


@pytest.mark.parametrize(
    "mime_type",
    [
        "audio/mpeg",
        "audio/x-wav",
        "audio/wave",
        "audio/vnd.wave",
        "audio/x-m4a",
        "AUDIO/MPEG",
        "audio/x-wav; charset=binary",
    ],
)
def test_upload_accepts_standard_audio_mime_aliases(mime_type: str) -> None:
    upload = AudioUpload(BytesIO(b"audio-bytes"), mime_type)
    assert audio_upload.read_audio(upload) == b"audio-bytes"
