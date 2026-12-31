from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypedDict
from urllib.parse import urlsplit

from core.tools.signature import sign_tool_file
from core.tools.utils.message_transformer import ToolFileMessageTransformer
from graphon.file import FileTransferMethod
from graphon.file import helpers as file_helpers
from libs.file_utils import normalize_basename
from libs.uuid_utils import canonical_uuid_or_none
from models.model import MessageFile, UploadFile
from models.tools import ToolFile

MAX_TOOL_FILE_EXTENSION_LENGTH = 10


@dataclass(frozen=True, slots=True)
class ResolvedToolFileUrl:
    url: str
    filename: str
    extension: str


def _split_url_file_part(url: str) -> tuple[str, str, str]:
    """Return `(file_part, stem, extension)` from the last path segment of `url`."""
    file_part = urlsplit(url).path.rsplit("/", 1)[-1]
    if "." in file_part:
        stem, ext = file_part.rsplit(".", 1)
        return file_part, stem, f".{ext}"
    return file_part, file_part, ""


def _extract_raw_tool_file_id(url: str) -> str:
    """Extract the raw tool-file identifier from a `/files/tools/...` or plain filename URL."""
    extracted = ToolFileMessageTransformer.extract_tool_file_id(url)
    if extracted is not None:
        return extracted
    _, stem, _ = _split_url_file_part(url)
    return stem


def extract_tool_file_uuid(message_file: MessageFile) -> str | None:
    """Extract and canonicalize the backing `ToolFile` UUID from a `MessageFile` row."""
    candidate = message_file.upload_file_id
    if not candidate and message_file.url:
        candidate = _extract_raw_tool_file_id(message_file.url)
    return canonical_uuid_or_none(candidate)


def resolve_tool_file_url(raw_url: str) -> ResolvedToolFileUrl:
    """Parse a stored or external tool-file URL, clamping and signing local tool-file references."""
    file_part, _, parsed_extension = _split_url_file_part(raw_url)
    if raw_url.startswith(("http://", "https://")):
        return ResolvedToolFileUrl(
            url=raw_url,
            filename=file_part,
            extension=parsed_extension,
        )
    raw_tool_file_id = _extract_raw_tool_file_id(raw_url)
    extension = (
        parsed_extension if parsed_extension and len(parsed_extension) <= MAX_TOOL_FILE_EXTENSION_LENGTH else ".bin"
    )
    signing_tool_file_id = canonical_uuid_or_none(raw_tool_file_id) or raw_tool_file_id
    return ResolvedToolFileUrl(
        url=sign_tool_file(tool_file_id=signing_tool_file_id, extension=extension),
        filename=file_part,
        extension=extension,
    )


def normalize_non_negative_size(size: object) -> int | None:
    """Return `size` when it is a non-negative integer (excluding `bool`), else `None`."""
    if isinstance(size, int) and not isinstance(size, bool) and size >= 0:
        return size
    return None


def normalize_tool_file_metadata(tool_file: ToolFile, *, extension: str) -> tuple[str, int | None]:
    """Return safe `(filename, size)` for a `ToolFile`, falling back to `{id}{extension}` and `None`."""
    filename = normalize_basename(tool_file.name) or f"{tool_file.id}{extension}"
    return filename, normalize_non_negative_size(tool_file.size)


class MessageFileInfoDict(TypedDict):
    related_id: str
    extension: str
    filename: str
    size: int
    mime_type: str
    transfer_method: str
    type: str
    url: str
    upload_file_id: str
    remote_url: str | None


def prepare_file_dict(
    message_file: MessageFile,
    upload_files_map: Mapping[str, UploadFile],
    tool_files_map: Mapping[str, ToolFile] | None = None,
) -> MessageFileInfoDict:
    """
    Prepare file dictionary for message end stream response.

    :param message_file: MessageFile instance
    :param upload_files_map: Mapping from upload_file_id to UploadFile
    :param tool_files_map: Optional mapping from canonical lowercase UUID strings to
        tenant-scoped, unscoped ``ToolFile`` rows (``ToolFile.agent_run_id IS NULL``);
        entries are trusted without re-checking tenant or ``agent_run_id`` ownership.
    :return: Dictionary containing file information
    """
    upload_file = None
    if message_file.transfer_method == FileTransferMethod.LOCAL_FILE and message_file.upload_file_id:
        upload_file = upload_files_map.get(message_file.upload_file_id)

    url = None
    filename = "file"
    mime_type = "application/octet-stream"
    size = 0
    extension = ""
    upload_file_id = message_file.upload_file_id or message_file.id

    match message_file.transfer_method:
        case FileTransferMethod.REMOTE_URL:
            url = message_file.url
            if message_file.url:
                filename, _, extension = _split_url_file_part(message_file.url)
        case FileTransferMethod.LOCAL_FILE:
            if upload_file:
                url = file_helpers.get_signed_file_url(upload_file_id=str(upload_file.id))
                filename = upload_file.name
                mime_type = upload_file.mime_type or "application/octet-stream"
                size = upload_file.size or 0
                extension = f".{upload_file.extension}" if upload_file.extension else ""
            elif message_file.upload_file_id:
                url = file_helpers.get_signed_file_url(upload_file_id=str(message_file.upload_file_id))
        case FileTransferMethod.TOOL_FILE:
            if message_file.url:
                resolved = resolve_tool_file_url(message_file.url)
                url = resolved.url
                filename = resolved.filename
                extension = resolved.extension
            if tool_files_map:
                lookup_id = extract_tool_file_uuid(message_file)
                tool_file = tool_files_map.get(lookup_id) if lookup_id else None
                if tool_file is not None:
                    filename, normalized_size = normalize_tool_file_metadata(tool_file, extension=extension)
                    mime_type = tool_file.mimetype or "application/octet-stream"
                    size = normalized_size if normalized_size is not None else 0
                    upload_file_id = tool_file.id
        case FileTransferMethod.DATASOURCE_FILE:
            pass

    transfer_method_value = message_file.transfer_method.value
    remote_url = message_file.url if message_file.transfer_method == FileTransferMethod.REMOTE_URL else ""
    return {
        "related_id": message_file.id,
        "extension": extension,
        "filename": filename,
        "size": size,
        "mime_type": mime_type,
        "transfer_method": transfer_method_value,
        "type": message_file.type,
        "url": url or "",
        "upload_file_id": upload_file_id,
        "remote_url": remote_url,
    }
