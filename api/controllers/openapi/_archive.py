"""A folder upload: the request caps its route sets, and the zip its parts become under path rules and limits."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

from constants import BYTES_PER_MIB
from controllers.openapi._contract import CapRequestBody, multipart_header_allowance
from controllers.openapi._errors import ErrorDetail, OpenApiError
from controllers.openapi._multipart import folder_streams
from controllers.openapi._upload import UploadParts, file_fields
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
    """One route's folder field. ``noun`` names the folder in messages, as in "The skill folder has no files"."""

    payload: type[BaseModel]
    noun: str
    max_entries: Callable[[], int]
    max_bytes: Callable[[], int]
    invalid: type[OpenApiError]
    too_large: type[OpenApiError]

    def parts(self) -> int:
        """The most multipart parts a request may carry: one per file, plus the other fields."""
        return self.max_entries() + len(self.payload.model_fields) - len(file_fields(self.payload))

    def cap(self) -> CapRequestBody:
        return CapRequestBody(
            max_bytes=lambda: self.max_bytes() + multipart_header_allowance(self.parts()),
            max_parts=self.parts,
            folder=self.limits,
        )

    def limits(self) -> ArchiveLimits:
        return ArchiveLimits(max_entries=self.max_entries(), max_bytes=self.max_bytes())

    def _options(self) -> ArchiveOptions:
        return ArchiveOptions(StrictPathPolicy(), self.limits())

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
