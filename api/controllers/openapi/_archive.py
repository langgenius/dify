"""A folder upload: the zip or the files its parts become, under path rules and limits."""

from __future__ import annotations

from dataclasses import dataclass

from constants import BYTES_PER_MIB
from controllers.openapi._errors import ErrorDetail, OpenApiError
from controllers.openapi._multipart import folder_streams
from controllers.openapi._upload import UploadLimits, UploadParts
from libs.archive_writer import (
    ArchiveEmptyError,
    ArchiveError,
    ArchiveLimitKind,
    ArchiveLimits,
    ArchiveOptions,
    ArchivePathError,
    ArchiveTooLargeError,
    StrictPathPolicy,
    entries_from_folder,
    read_entries,
    write_archive,
)


@dataclass(frozen=True)
class FolderUpload:
    """One folder field. ``noun`` names the folder in messages, as in "The skill folder has no files"."""

    limits: UploadLimits
    noun: str
    invalid: type[OpenApiError]
    too_large: type[OpenApiError]

    def _options(self) -> ArchiveOptions:
        limits = ArchiveLimits(max_entries=self.limits.max_files(), max_bytes=self.limits.max_bytes())
        return ArchiveOptions(StrictPathPolicy(), limits)

    def _rejection(self, error: ArchiveError) -> OpenApiError:
        if isinstance(error, ArchiveTooLargeError):
            if error.kind is ArchiveLimitKind.ENTRIES:
                return self.too_large(f"The {self.noun} has more than {error.limit} files")
            return self.too_large(f"The {self.noun} is over {error.limit // BYTES_PER_MIB} MiB")
        if isinstance(error, ArchivePathError):
            detail = ErrorDetail(type=error.reason.value, loc=[error.path], msg=error.reason.message)
            return self.invalid(str(error), details=[detail])
        if isinstance(error, ArchiveEmptyError):
            return self.invalid(f"The {self.noun} has no files")
        raise error

    def archive(self, folder: UploadParts) -> bytes:
        """The folder as a zip, after dropping OS junk files; raises ``invalid`` or ``too_large``."""
        try:
            result = write_archive(entries_from_folder(folder_streams(folder)), self._options())
        except ArchiveError as error:
            raise self._rejection(error) from error
        try:
            return result.file.read()
        finally:
            result.file.close()

    def files(self, folder: UploadParts) -> dict[str, bytes]:
        """The folder's files by path, under the same rules as ``archive``."""
        try:
            return read_entries(entries_from_folder(folder_streams(folder)), self._options())
        except ArchiveError as error:
            raise self._rejection(error) from error
