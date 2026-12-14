import pytest

from services.errors.file import FileTooLargeError
from services.file_upload_policy import FileUploadPolicy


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
