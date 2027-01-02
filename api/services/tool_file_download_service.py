"""Application service for signed ToolFile downloads."""

from collections.abc import Collection, Iterator
from typing import NamedTuple, Protocol
from uuid import UUID

from core.tools.signature import sign_tool_file, verify_tool_file_signature
from core.workflow.file_reference import resolve_file_record_id
from graphon.file import FILE_MODEL_IDENTITY, File, FileTransferMethod, FileType


class ToolFileDownloadAccessDeniedError(PermissionError):
    pass


class ToolFileDownloadNotFoundError(LookupError):
    pass


class ToolFileDownloadSource(Protocol):
    def get_file_generator_by_tool_file_id(
        self,
        tool_file_id: str,
    ) -> tuple[Iterator[bytes] | None, File | None]: ...


class OwnedVideoQuery(Protocol):
    def owned_mp4_ids(self, *, tenant_id: str, user_id: str, file_ids: Collection[str]) -> set[str]: ...


def _video_id(item: dict[str, object]) -> str | None:
    """Extract a candidate UUID from a serialized tool video. Output JSON alone never establishes ownership."""
    if (
        item.get("dify_model_identity") != FILE_MODEL_IDENTITY
        or item.get("transfer_method") != FileTransferMethod.TOOL_FILE
        or item.get("type") != FileType.VIDEO
        or item.get("mime_type") != "video/mp4"
        or not isinstance(item.get("url"), str)
    ):
        return None
    reference = item.get("reference") or item.get("related_id")
    record_id = resolve_file_record_id(reference) if isinstance(reference, str) else None
    if not record_id:
        return None
    try:
        return str(UUID(record_id))
    except ValueError:
        return None


class ToolFileDownload(NamedTuple):
    content: Iterator[bytes]
    mime_type: str | None
    filename: str | None
    size: int


class ToolFileDownloadService:
    def __init__(self, *, tool_files: ToolFileDownloadSource, videos: OwnedVideoQuery) -> None:
        self._tool_files = tool_files
        self._videos = videos

    def refresh_video_previews(self, *, outputs: object, tenant_id: str, user_id: str) -> None:
        """Refresh the runner's MP4 links in a detached result only. Leave all other output values intact."""
        if not isinstance(outputs, dict):
            return
        candidates = [
            (item, file_id)
            for value in outputs.values()
            for item in (value if isinstance(value, list) else [value])
            if isinstance(item, dict) and (file_id := _video_id(item)) is not None
        ]
        if candidates:
            owned = self._videos.owned_mp4_ids(
                tenant_id=tenant_id, user_id=user_id, file_ids={file_id for _, file_id in candidates}
            )
            for item, file_id in candidates:
                if file_id in owned:
                    item["url"] = sign_tool_file(file_id, ".mp4")

    def get_signed_file(
        self,
        *,
        file_id: str,
        timestamp: str,
        nonce: str,
        sign: str,
    ) -> ToolFileDownload:
        if not verify_tool_file_signature(
            file_id=file_id,
            timestamp=timestamp,
            nonce=nonce,
            sign=sign,
        ):
            raise ToolFileDownloadAccessDeniedError

        content, file = self._tool_files.get_file_generator_by_tool_file_id(tool_file_id=file_id)
        if content is None or file is None:
            raise ToolFileDownloadNotFoundError

        return ToolFileDownload(
            content=content,
            mime_type=file.mime_type,
            filename=file.filename,
            size=file.size,
        )
