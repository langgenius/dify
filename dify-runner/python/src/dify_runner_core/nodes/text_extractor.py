"""Worker-only document extraction for authorized UTF-8 uploads."""

from typing import override

from graphon.enums import WorkflowNodeExecutionStatus
from graphon.file import File, FileTransferMethod
from graphon.node_events import NodeRunResult
from graphon.nodes.document_extractor import DocumentExtractorNode


class TextExtractor(DocumentExtractorNode):
    def __init__(self, *args, read_text, **kwargs):
        super().__init__(*args, **kwargs)
        self._read_text = read_text

    @override
    def _run(self) -> NodeRunResult:
        """Read through the host only; never fall through to URL or local filesystem extraction."""
        segment = self.runtime_state.variable_pool.get(self.node_data.variable_selector)
        file = segment.value if segment else None
        if (
            not isinstance(file, File)
            or file.transfer_method != FileTransferMethod.LOCAL_FILE
            or not file.related_id
        ):
            raise ValueError("Expected an authorized local document")
        text = self._read_text(file.related_id)
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"text": text}
        )
