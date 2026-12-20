"""Filename and size policy shared by file-upload entry points."""

import os
from dataclasses import dataclass
from typing import IO

from configs import dify_config
from constants import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from services.errors.file import BlockedFileExtensionError, FileTooLargeError, UnsupportedFileTypeError

_BYTES_PER_MIB = 1024 * 1024


@dataclass(frozen=True, slots=True)
class FileUploadPolicy:
    file_size_limit_mib: int
    image_size_limit_mib: int
    video_size_limit_mib: int
    audio_size_limit_mib: int
    blocked_extensions: frozenset[str]

    def _size_limit_mib(self, *, extension: str, default_file_size_limit: int | None) -> int:
        """Return the media limit or the non-media override in MiB, preserving an explicit zero."""
        if extension in IMAGE_EXTENSIONS:
            return self.image_size_limit_mib
        if extension in VIDEO_EXTENSIONS:
            return self.video_size_limit_mib
        if extension in AUDIO_EXTENSIONS:
            return self.audio_size_limit_mib
        return self.file_size_limit_mib if default_file_size_limit is None else default_file_size_limit

    def size_limit(self, *, extension: str, default_file_size_limit: int | None = None) -> int:
        """Return the inclusive byte limit for the extension and optional non-media override."""
        limit_mib = self._size_limit_mib(extension=extension, default_file_size_limit=default_file_size_limit)
        return limit_mib * _BYTES_PER_MIB

    def prepare_upload(
        self,
        *,
        filename: str,
        size: int,
        allowed_extensions: frozenset[str] | None,
        default_file_size_limit: int | None,
    ) -> tuple[str, str]:
        """Validate the filename and byte count before creating any database or storage artifact.

        Return the normalized name and extension at or below the effective limit.
        Larger uploads raise FileTooLargeError with that same limit in MiB.
        """
        extension = os.path.splitext(filename)[1].lstrip(".").lower()
        if any(separator in filename for separator in ("/", "\\")):
            raise ValueError("Filename contains invalid characters")
        if len(filename) > 200:
            filename = filename.split(".")[0][:200] + "." + extension
        if extension and extension in self.blocked_extensions:
            raise BlockedFileExtensionError(f"File extension '.{extension}' is not allowed for security reasons")
        if allowed_extensions is not None and extension not in allowed_extensions:
            raise UnsupportedFileTypeError()
        limit_mib = self._size_limit_mib(extension=extension, default_file_size_limit=default_file_size_limit)
        if size > limit_mib * _BYTES_PER_MIB:
            raise FileTooLargeError(f"File size exceeded. The limit is {limit_mib} MiB.")
        return filename, extension


def configured_file_upload_policy() -> FileUploadPolicy:
    """Read deployment limits for composition and existing upload-limit consumers."""
    return FileUploadPolicy(
        file_size_limit_mib=dify_config.UPLOAD_FILE_SIZE_LIMIT,
        image_size_limit_mib=dify_config.UPLOAD_IMAGE_FILE_SIZE_LIMIT,
        video_size_limit_mib=dify_config.UPLOAD_VIDEO_FILE_SIZE_LIMIT,
        audio_size_limit_mib=dify_config.UPLOAD_AUDIO_FILE_SIZE_LIMIT,
        blocked_extensions=frozenset(dify_config.UPLOAD_FILE_EXTENSION_BLACKLIST),
    )


def file_size_limit(*, extension: str, default_file_size_limit: int | None = None) -> int:
    return configured_file_upload_policy().size_limit(
        extension=extension,
        default_file_size_limit=default_file_size_limit,
    )


def is_file_size_within_limit(*, extension: str, file_size: int, default_file_size_limit: int | None = None) -> bool:
    return file_size <= file_size_limit(extension=extension, default_file_size_limit=default_file_size_limit)


def upload_content_limit_bytes(*, filename: str, default_file_size_limit: int | None = None) -> int:
    """Return the inclusive byte limit for a named upload under the current policy."""
    extension = os.path.splitext(filename)[1].lstrip(".").lower()
    return file_size_limit(extension=extension, default_file_size_limit=default_file_size_limit)


def read_upload_content(*, stream: IO[bytes], max_bytes: int) -> bytes:
    """Read an upload without holding more than ``max_bytes`` plus one byte.

    Preconditions: ``stream`` is positioned at the start of the upload and
    ``max_bytes`` is the effective inclusive limit. Returns the complete content
    when it fits; otherwise raises ``FileTooLargeError`` after reading at most one
    byte past the limit.
    """
    content = stream.read(max_bytes + 1)
    if len(content) > max_bytes:
        limit_mib = max_bytes // _BYTES_PER_MIB
        raise FileTooLargeError(f"File size exceeded. The limit is {limit_mib} MiB.")
    return content
