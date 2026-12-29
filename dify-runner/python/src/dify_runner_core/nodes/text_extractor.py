"""Worker-only document extraction for host-authorized uploads (UTF-8 and rich document formats)."""

from typing import override

from graphon.enums import WorkflowNodeExecutionStatus
from graphon.file import File, FileTransferMethod
from graphon.node_events import NodeRunResult
from graphon.nodes.document_extractor import DocumentExtractorNode
from graphon.nodes.document_extractor.entities import UnstructuredApiConfig
from graphon.nodes.document_extractor.node import (
    _extract_text_by_file_extension,
    _extract_text_by_mime_type,
)
from graphon.variables.segments import ArrayStringSegment


def _extract_bytes(data: bytes, *, mime_type: str, extension: str) -> str:
    cfg = UnstructuredApiConfig()
    ext = f".{extension.lstrip('.').lower()}" if extension else ""
    if ext:
        try:
            return _extract_text_by_file_extension(
                file_content=data, file_extension=ext, unstructured_api_config=cfg
            )
        except Exception:
            if not mime_type:
                raise
    if mime_type:
        return _extract_text_by_mime_type(
            file_content=data, mime_type=mime_type, unstructured_api_config=cfg
        )
    return data.decode("utf-8")


class TextExtractor(DocumentExtractorNode):
    def __init__(self, *args, read_text=None, read_bytes=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._read_text = read_text
        self._read_bytes = read_bytes

    def _extract_one(self, file: object) -> str:
        if (
            not isinstance(file, File)
            or file.transfer_method != FileTransferMethod.LOCAL_FILE
            or not file.related_id
        ):
            raise ValueError("Expected an authorized local document")
        if self._read_bytes is not None:
            raw, _filename, mime_type, extension = self._read_bytes(file.related_id)
            return _extract_bytes(
                raw,
                mime_type=mime_type or (file.mime_type or ""),
                extension=extension or (file.extension or ""),
            )
        if self._read_text is not None:
            return self._read_text(file.related_id)
        raise ValueError("Missing host document reader")

    @override
    def _run(self) -> NodeRunResult:
        """Read through the host only; never fall through to URL or local filesystem extraction."""
        segment = self.runtime_state.variable_pool.get(self.node_data.variable_selector)
        value = segment.value if segment else None
        if isinstance(value, list):
            texts = [self._extract_one(item) for item in value if item is not None]
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                outputs={"text": ArrayStringSegment(value=texts)},
            )
        text = self._extract_one(value)
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"text": text}
        )
