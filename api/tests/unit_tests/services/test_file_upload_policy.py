import pytest

from services.errors.file import FileTooLargeError
from services.file_upload_policy import (
    FileUploadPolicy,
    read_upload_content,
    upload_content_limit_bytes,
)


@pytest.mark.parametrize(
    ("filename", "override", "limit_mib"),
    [
        ("notes.pdf", None, 15),
        ("notes.pdf", 7, 7),
        ("notes.pdf", 0, 0),
        ("photo.JPG", 7, 3),
        ("video.mp4", 7, 20),
        ("audio.mp3", 7, 5),
    ],
)
def test_prepare_upload_reports_effective_limit(filename: str, override: int | None, limit_mib: int) -> None:
    """Accept the exact limit and report the same limit when the upload is one byte too large."""
    policy = FileUploadPolicy(
        file_size_limit_mib=15,
        image_size_limit_mib=3,
        video_size_limit_mib=20,
        audio_size_limit_mib=5,
        blocked_extensions=frozenset(),
    )
    limit_bytes = limit_mib * 1024 * 1024
    extension = filename.rsplit(".", 1)[1].lower()

    assert policy.size_limit(extension=extension, default_file_size_limit=override) == limit_bytes
    assert policy.prepare_upload(
        filename=filename, size=limit_bytes, allowed_extensions=None, default_file_size_limit=override
    ) == (filename, extension)

    with pytest.raises(FileTooLargeError) as raised:
        policy.prepare_upload(
            filename=filename, size=limit_bytes + 1, allowed_extensions=None, default_file_size_limit=override
        )
    assert raised.value.description == f"File size exceeded. The limit is {limit_mib} MiB."


class _TrackingStream:
    def __init__(self, size: int) -> None:
        self.size = size
        self.read_sizes: list[int] = []

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            raise AssertionError("upload stream must be read with a bound")
        self.read_sizes.append(size)
        return b"x" * min(size, self.size)


def test_read_upload_content_bounds_stream_reads_and_reports_limit() -> None:
    """The upload reader asks for at most one byte beyond the limit and rejects the overflow."""
    max_bytes = 1024 * 1024
    stream = _TrackingStream(max_bytes + 10)
    with pytest.raises(FileTooLargeError) as raised:
        read_upload_content(stream=stream, max_bytes=max_bytes)
    assert stream.read_sizes == [max_bytes + 1]
    assert raised.value.description == "File size exceeded. The limit is 1 MiB."

    exact = _TrackingStream(max_bytes)
    assert len(read_upload_content(stream=exact, max_bytes=max_bytes)) == max_bytes
    assert exact.read_sizes == [max_bytes + 1]


def test_upload_content_limit_bytes_matches_named_file_policy() -> None:
    from tests.helpers.unit.config_override import config_overrides_context

    with config_overrides_context(UPLOAD_IMAGE_FILE_SIZE_LIMIT=3, UPLOAD_FILE_SIZE_LIMIT=15):
        assert upload_content_limit_bytes(filename="photo.jpg") == 3 * 1024 * 1024
        assert upload_content_limit_bytes(filename="notes.pdf", default_file_size_limit=7) == 7 * 1024 * 1024
