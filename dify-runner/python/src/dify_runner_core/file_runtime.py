"""Host-backed Graphon file runtime, reference factory, tool file manager, and attachment loader. No API imports."""

from __future__ import annotations

import mimetypes
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.file import File, FileTransferMethod, FileType
from graphon.file.file_factory import get_file_type_by_mime_type
from graphon.file.protocols import WorkflowFileRuntimeProtocol
from graphon.http.protocols import HttpResponseProtocol
from graphon.nodes.llm.runtime_protocols import RetrieverAttachmentLoaderProtocol
from graphon.nodes.protocols import (
    FileReferenceFactoryProtocol,
    ToolFileManagerProtocol,
)

ReadRuntimeFileFn = Callable[[str, str, str], bytes]
WriteToolFileRpcFn = Callable[[str, str, bytes], rt.StoredFile]
LoadAttachmentsRpcFn = Callable[[list[str]], Sequence[rt.StoredFile]]


@dataclass(frozen=True)
class FileGrantInfo:
    """Authorized file metadata and optional host-signed URL known to the standalone worker."""

    file_id: str
    size_bytes: int = -1
    filename: str = ""
    mime_type: str = ""
    extension: str = ""
    signed_url: str = ""
    transfer_method: str = "local_file"
    file_type: str = ""
    remote_url: str = ""


def normalize_file_grant(file_id: str, raw: FileGrantInfo | tuple[Any, ...]) -> FileGrantInfo:
    """Accept either FileGrantInfo or legacy 4-tuple (size, filename, mime_type, extension)."""
    if isinstance(raw, FileGrantInfo):
        return raw
    size = int(raw[0]) if len(raw) > 0 else -1
    filename = str(raw[1] or "") if len(raw) > 1 else ""
    mime_type = str(raw[2] or "") if len(raw) > 2 else ""
    extension = str(raw[3] or "") if len(raw) > 3 else ""
    return FileGrantInfo(
        file_id=file_id,
        size_bytes=size,
        filename=filename,
        mime_type=mime_type,
        extension=extension,
    )


def _normalize_extension(ext: str | None, filename: str | None, mime_type: str | None) -> str:
    if ext:
        return ext if ext.startswith(".") else f".{ext}"
    if filename and "." in filename:
        suffix = filename.rsplit(".", 1)[-1].strip()
        if suffix and "/" not in suffix:
            return f".{suffix}"
    if mime_type:
        guessed = mimetypes.guess_extension(mime_type.split(";", 1)[0].strip())
        if guessed:
            return guessed
    return ".bin"


def _normalize_mime_type(mime_type: str | None, filename: str | None, ext: str | None) -> str:
    if mime_type:
        return mime_type.split(";", 1)[0].strip()
    candidate = filename or (f"file{ext}" if ext else "")
    if candidate:
        guessed, _ = mimetypes.guess_type(candidate)
        if guessed:
            return guessed
    return "application/octet-stream"


def _resolve_file_type(raw_type: object, mime_type: str) -> FileType:
    if isinstance(raw_type, FileType):
        return raw_type
    if isinstance(raw_type, str) and raw_type and raw_type != "custom":
        try:
            return FileType(raw_type)
        except ValueError:
            pass
    try:
        return get_file_type_by_mime_type(mime_type)
    except Exception:  # noqa: BLE001
        return FileType.DOCUMENT


class _HostBytesHttpResponse(HttpResponseProtocol):
    """In-memory HTTP response wrapper returned by HostWorkflowFileRuntime.http_get."""

    def __init__(self, content: bytes, status_code: int = 200, headers: Mapping[str, str] | None = None) -> None:
        self._content = content
        self._status_code = status_code
        self._headers = dict(headers or {})

    @property
    def status_code(self) -> int:
        return self._status_code

    @property
    def content(self) -> bytes:
        return self._content

    @property
    def text(self) -> str:
        return self._content.decode("utf-8", errors="replace")

    @property
    def headers(self) -> Mapping[str, str]:
        return self._headers

    @property
    def is_success(self) -> bool:
        return 200 <= self._status_code < 300

    def raise_for_status(self) -> None:
        if not self.is_success:
            raise ValueError(f"Remote file fetch failed with HTTP {self._status_code}")


@dataclass(frozen=True)
class StoredToolFileRecord:
    """Worker-side tool file handle satisfying Graphon's ToolFileManagerProtocol return contract."""

    id: str
    name: str
    mimetype: str
    size: int
    extension: str = ""
    url: str = ""
    file_key: str = ""


class HostWorkflowFileRuntime(WorkflowFileRuntimeProtocol):
    """Worker-side WorkflowFileRuntimeProtocol delegating byte reads and signed URLs to RuntimeHost."""

    def __init__(
        self,
        *,
        file_grants: Mapping[str, FileGrantInfo | tuple[Any, ...]] | None = None,
        read_runtime_file: ReadRuntimeFileFn | None = None,
        read_bytes: Callable[[tuple[str, ...], str, str], tuple[bytes, str, str, str]] | None = None,
    ) -> None:
        self.known_files: dict[str, FileGrantInfo] = {
            fid: normalize_file_grant(fid, raw) for fid, raw in (file_grants or {}).items()
        }
        self._read_runtime_file = read_runtime_file
        self._read_bytes = read_bytes

    @classmethod
    def from_capabilities(cls, capabilities: Any) -> HostWorkflowFileRuntime:
        existing = getattr(capabilities, "file_runtime", None)
        if isinstance(existing, cls):
            return existing
        return cls(
            file_grants=getattr(capabilities, "file_grants", None),
            read_runtime_file=getattr(capabilities, "read_runtime_file", None),
            read_bytes=getattr(capabilities, "read_bytes", None),
        )

    def register_grant(self, grant: FileGrantInfo) -> None:
        if grant.file_id:
            self.known_files[grant.file_id] = grant

    @property
    def multimodal_send_format(self) -> str:
        return "base64"

    def http_get(self, url: str, *, follow_redirects: bool = True) -> HttpResponseProtocol:
        _ = follow_redirects
        if self._read_runtime_file is None:
            raise RuntimeError("Remote URL fetching is unavailable without host runtime file reader")
        data = self._read_runtime_file("remote_url", "", url)
        return _HostBytesHttpResponse(data)

    def storage_load(self, path: str, *, stream: bool = False) -> bytes | Generator[bytes, None, None]:
        _ = path, stream
        raise RuntimeError("Direct storage paths are unavailable inside standalone runner worker")

    def load_file_bytes(self, *, file: File) -> bytes:
        tm = file.transfer_method.value if hasattr(file.transfer_method, "value") else str(file.transfer_method)
        fid = file.related_id or ""
        if tm == FileTransferMethod.REMOTE_URL.value:
            if not file.remote_url:
                raise ValueError("Missing remote_url on file")
            return self.http_get(file.remote_url).content
        if self._read_runtime_file is not None:
            return self._read_runtime_file(tm, fid, file.remote_url or "")
        if tm == FileTransferMethod.LOCAL_FILE.value and self._read_bytes is not None and fid:
            raw, _, _, _ = self._read_bytes((), "", fid)
            return raw
        raise RuntimeError(f"Host file byte reader unavailable for {tm}:{fid}")

    def resolve_file_url(self, *, file: File, for_external: bool = True) -> str | None:
        if file.transfer_method == FileTransferMethod.REMOTE_URL:
            return file.remote_url
        fid = file.related_id or ""
        if not fid:
            return file.remote_url
        if file.transfer_method == FileTransferMethod.TOOL_FILE:
            return self.resolve_tool_file_url(
                tool_file_id=fid,
                extension=file.extension or ".bin",
                for_external=for_external,
            )
        return self.resolve_upload_file_url(upload_file_id=fid, for_external=for_external)

    def resolve_upload_file_url(
        self,
        *,
        upload_file_id: str,
        as_attachment: bool = False,
        for_external: bool = True,
    ) -> str:
        _ = for_external
        info = self.known_files.get(upload_file_id)
        if info is not None and info.signed_url:
            if as_attachment and "as_attachment=" not in info.signed_url:
                sep = "&" if "?" in info.signed_url else "?"
                return f"{info.signed_url}{sep}as_attachment=true"
            return info.signed_url
        suffix = "?as_attachment=true" if as_attachment else ""
        return f"/files/{upload_file_id}/file-preview{suffix}"

    def resolve_tool_file_url(
        self,
        *,
        tool_file_id: str,
        extension: str,
        for_external: bool = True,
    ) -> str:
        _ = for_external
        info = self.known_files.get(tool_file_id)
        if info is not None and info.signed_url:
            return info.signed_url
        ext = extension if extension.startswith(".") else (f".{extension}" if extension else ".bin")
        return f"/files/tools/{tool_file_id}{ext}"

    def verify_preview_signature(
        self,
        *,
        preview_kind: Literal["image", "file"],
        file_id: str,
        timestamp: str,
        nonce: str,
        sign: str,
    ) -> bool:
        _ = preview_kind, file_id, timestamp, nonce, sign
        return False


class HostFileReferenceFactory(FileReferenceFactoryProtocol):
    """Hydrate wire file mappings into Graphon File objects using host-granted metadata."""

    def __init__(self, runtime: HostWorkflowFileRuntime) -> None:
        self.runtime = runtime

    def build_from_mapping(self, *, mapping: Mapping[str, Any]) -> File:
        raw_tm = str(mapping.get("transfer_method") or "")
        transfer_method = FileTransferMethod.value_of(raw_tm)
        if transfer_method == FileTransferMethod.REMOTE_URL:
            remote_url = str(mapping.get("url") or mapping.get("remote_url") or "")
            if not remote_url:
                raise ValueError("Missing url for remote_url file")
            url_path = urlsplit(remote_url).path
            url_name = url_path.rsplit("/", 1)[-1] if "/" in url_path else url_path
            filename = str(mapping.get("filename") or url_name or "remote_file")
            mime_type = _normalize_mime_type(
                mapping.get("mime_type"),
                filename,
                mapping.get("extension"),
            )
            extension = _normalize_extension(mapping.get("extension"), filename, mime_type)
            file_type = _resolve_file_type(mapping.get("type"), mime_type)
            raw_size = mapping.get("size")
            size = int(raw_size) if isinstance(raw_size, int) else -1
            return File(
                file_id=mapping.get("id") if isinstance(mapping.get("id"), str) else None,
                file_type=file_type,
                transfer_method=FileTransferMethod.REMOTE_URL,
                remote_url=remote_url,
                filename=filename,
                extension=extension,
                mime_type=mime_type,
                size=size,
            )

        record_id = str(
            mapping.get("tool_file_id")
            or mapping.get("upload_file_id")
            or mapping.get("datasource_file_id")
            or mapping.get("related_id")
            or mapping.get("reference")
            or ""
        )
        if not record_id:
            raise ValueError(f"Missing file identifier for {transfer_method}")
        grant = self.runtime.known_files.get(record_id)
        raw_filename = mapping.get("filename") or (grant.filename if grant else "") or record_id
        filename = str(raw_filename)
        raw_ext = mapping.get("extension") or (grant.extension if grant else None)
        raw_mime = mapping.get("mime_type") or (grant.mime_type if grant else None)
        mime_type = _normalize_mime_type(
            str(raw_mime) if raw_mime else None,
            filename,
            str(raw_ext) if raw_ext else None,
        )
        extension = _normalize_extension(
            str(raw_ext) if raw_ext else None,
            filename,
            mime_type,
        )
        raw_type = mapping.get("type") or (grant.file_type if grant else None)
        file_type = _resolve_file_type(raw_type, mime_type)
        raw_size = mapping.get("size")
        if isinstance(raw_size, int) and raw_size >= 0:
            size = raw_size
        elif grant is not None and grant.size_bytes >= 0:
            size = grant.size_bytes
        else:
            size = -1
        signed_url = str(mapping.get("signed_url") or mapping.get("url") or (grant.signed_url if grant else ""))
        if signed_url and (grant is None or not grant.signed_url):
            self.runtime.register_grant(
                FileGrantInfo(
                    file_id=record_id,
                    size_bytes=size,
                    filename=filename,
                    mime_type=mime_type,
                    extension=extension,
                    signed_url=signed_url,
                    transfer_method=transfer_method.value,
                    file_type=file_type.value,
                )
            )
        return File(
            file_id=mapping.get("id") if isinstance(mapping.get("id"), str) else None,
            file_type=file_type,
            transfer_method=transfer_method,
            related_id=record_id,
            reference=record_id,
            filename=filename,
            extension=extension,
            mime_type=mime_type,
            size=size,
        )


def hydrate_runtime_value(raw: object, factory: HostFileReferenceFactory) -> object:
    """Recursively hydrate wire file dicts (single or list) into Graphon File objects."""
    if isinstance(raw, File):
        return raw
    if isinstance(raw, Mapping) and raw.get("transfer_method") in {
        "local_file",
        "remote_url",
        "tool_file",
        "datasource_file",
    }:
        try:
            return factory.build_from_mapping(mapping=raw)
        except ValueError:
            return raw
    if isinstance(raw, list) and raw:
        if all(
            isinstance(item, Mapping)
            and item.get("transfer_method") in {"local_file", "remote_url", "tool_file", "datasource_file"}
            for item in raw
        ):
            hydrated: list[object] = []
            for item in raw:
                try:
                    hydrated.append(factory.build_from_mapping(mapping=item))
                except ValueError:
                    return raw
            return hydrated
    return raw


class HostToolFileManager(ToolFileManagerProtocol):
    """ToolFileManagerProtocol persisting worker-generated binary files via WriteToolFileStream."""

    def __init__(
        self,
        runtime: HostWorkflowFileRuntime,
        write_tool_file: WriteToolFileRpcFn | None,
    ) -> None:
        self._runtime = runtime
        self._write_tool_file = write_tool_file

    def create_file_by_raw(
        self,
        *,
        file_binary: bytes,
        mimetype: str,
        filename: str | None = None,
    ) -> StoredToolFileRecord:
        if self._write_tool_file is None:
            raise RuntimeError("Host tool file writer is not configured")
        effective_mime = mimetype or "application/octet-stream"
        ext = _normalize_extension(None, filename, effective_mime)
        effective_name = filename or f"file{ext}"
        stored = self._write_tool_file(effective_name, effective_mime, file_binary)
        stored_ext = _normalize_extension(stored.extension or None, stored.name or effective_name, stored.mime_type)
        stored_mime = stored.mime_type or effective_mime
        file_type = _resolve_file_type(stored.file_type or None, stored_mime)
        self._runtime.register_grant(
            FileGrantInfo(
                file_id=stored.file_id,
                size_bytes=int(stored.size_bytes),
                filename=stored.name or effective_name,
                mime_type=stored_mime,
                extension=stored_ext,
                signed_url=stored.url,
                transfer_method="tool_file",
                file_type=file_type.value,
            )
        )
        return StoredToolFileRecord(
            id=stored.file_id,
            name=stored.name or effective_name,
            mimetype=stored_mime,
            size=int(stored.size_bytes),
            extension=stored_ext,
            url=stored.url,
        )

    def get_file_generator_by_tool_file_id(self, tool_file_id: str) -> tuple[Any, File | None]:
        info = self._runtime.known_files.get(tool_file_id)
        if info is None:
            return None, None
        mime = _normalize_mime_type(info.mime_type, info.filename, info.extension)
        ext = _normalize_extension(info.extension, info.filename, mime)
        ftype = _resolve_file_type(info.file_type, mime)
        file_obj = File(
            file_type=ftype,
            transfer_method=FileTransferMethod.TOOL_FILE,
            related_id=tool_file_id,
            reference=tool_file_id,
            filename=info.filename or tool_file_id,
            extension=ext,
            mime_type=mime,
            size=info.size_bytes,
        )
        return iter(()), file_obj


class HostRetrieverAttachmentLoader(RetrieverAttachmentLoaderProtocol):
    """Load retriever segment image attachments through KnowledgeService.LoadRetrieverAttachments."""

    def __init__(
        self,
        runtime: HostWorkflowFileRuntime,
        factory: HostFileReferenceFactory,
        load_attachments: LoadAttachmentsRpcFn,
    ) -> None:
        self._runtime = runtime
        self._factory = factory
        self._load_attachments = load_attachments

    def load(self, *, segment_id: str) -> Sequence[File]:
        if not segment_id:
            return ()
        stored_files = self._load_attachments([segment_id])
        result: list[File] = []
        for f in stored_files:
            ext = _normalize_extension(f.extension or None, f.name, f.mime_type)
            mime = _normalize_mime_type(f.mime_type or None, f.name, ext)
            self._runtime.register_grant(
                FileGrantInfo(
                    file_id=f.file_id,
                    size_bytes=int(f.size_bytes),
                    filename=f.name,
                    mime_type=mime,
                    extension=ext,
                    signed_url=f.url,
                    transfer_method=f.transfer_method or "local_file",
                    file_type=f.file_type or FileType.IMAGE.value,
                )
            )
            result.append(
                self._factory.build_from_mapping(
                    mapping={
                        "upload_file_id": f.file_id,
                        "transfer_method": f.transfer_method or "local_file",
                        "type": f.file_type or FileType.IMAGE.value,
                        "filename": f.name,
                        "extension": ext,
                        "mime_type": mime,
                        "size": int(f.size_bytes),
                        "signed_url": f.url,
                    }
                )
            )
        return result
