import io
import tempfile
import zipfile
from collections.abc import Mapping
from typing import Final

import pandas as pd
import pytest
from docx import Document
from odfdo import Document as OdfDocument
from odfdo import Paragraph

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.file import File, FileTransferMethod, FileType
from graphon.http import HttpClientProtocol, HttpResponse
from graphon.node_events import NodeRunResult
from graphon.nodes.document_extractor import DocumentExtractorNode, DocumentExtractorNodeData
from graphon.nodes.document_extractor.entities import UnstructuredApiConfig
from graphon.nodes.document_extractor.exc import TextExtractionError, UnsupportedFileTypeError
from graphon.nodes.document_extractor.node import (
    _extract_text_from_docx,
    _extract_text_from_excel,
    _extract_text_from_file,
    _extract_text_from_pdf,
    _extract_text_from_plain_text,
    _normalize_docx_zip,
)
from graphon.runtime import InitParams, RuntimeState, VariablePool
from graphon.variables import ArrayFileSegment, FileSegment
from graphon.variables.segments import ArrayStringSegment
from graphon.variables.variables import ArrayFileVariable, StringVariable
from tests.workflow_test_utils import build_test_graph_init_params

VARIABLE_SELECTOR: Final[tuple[str, str]] = ("node_id", "variable_name")


class _RecordingHttpClient:
    """Typed ``HttpClientProtocol`` fake that records GET URLs and returns a configured ``HttpResponse``.

    Preconditions: ``response`` is either an ``HttpResponse`` instance or ``None`` (defaults to HTTP 200 ``b""``).
    Postconditions: ``get()`` appends the requested URL to ``requested_urls`` and returns ``self.response``;
    non-GET methods raise ``NotImplementedError``.
    """

    def __init__(self, response: HttpResponse | None = None) -> None:
        self.response = response or HttpResponse(status_code=200, content=b"")
        self.requested_urls: list[str] = []

    @property
    def max_retries_exceeded_error(self) -> type[Exception]:
        return RuntimeError

    @property
    def request_error(self) -> type[Exception]:
        return RuntimeError

    def get(self, url: str, max_retries: int = 3, **kwargs: object) -> HttpResponse:
        del max_retries, kwargs
        self.requested_urls.append(url)
        return self.response

    def head(self, url: str, max_retries: int = 3, **kwargs: object) -> HttpResponse:
        del url, max_retries, kwargs
        raise NotImplementedError

    def post(self, url: str, max_retries: int = 3, **kwargs: object) -> HttpResponse:
        del url, max_retries, kwargs
        raise NotImplementedError

    def put(self, url: str, max_retries: int = 3, **kwargs: object) -> HttpResponse:
        del url, max_retries, kwargs
        raise NotImplementedError

    def delete(self, url: str, max_retries: int = 3, **kwargs: object) -> HttpResponse:
        del url, max_retries, kwargs
        raise NotImplementedError

    def patch(self, url: str, max_retries: int = 3, **kwargs: object) -> HttpResponse:
        del url, max_retries, kwargs
        raise NotImplementedError


class _FakePdfTextPage:
    """Typed fake for a pypdfium2 text page tracking ``close()`` cleanup."""

    def __init__(self, text: str) -> None:
        self._text = text
        self.closed = False

    def get_text_range(self) -> str:
        return self._text

    def close(self) -> None:
        self.closed = True


class _FakePdfPage:
    """Typed fake for a pypdfium2 page yielding a ``_FakePdfTextPage`` and tracking ``close()`` cleanup."""

    def __init__(self, text_page: _FakePdfTextPage) -> None:
        self._text_page = text_page
        self.closed = False

    def get_textpage(self) -> _FakePdfTextPage:
        return self._text_page

    def close(self) -> None:
        self.closed = True


class _FakePdfDocument:
    """Typed context-manager fake for ``pypdfium2.PdfDocument`` yielding configured pages."""

    def __init__(self, pages: list[_FakePdfPage]) -> None:
        self._pages = pages

    def __enter__(self) -> list[_FakePdfPage]:
        return self._pages

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        return None


class _FakeExcelFile:
    """Typed fake for ``pandas.ExcelFile`` recording sheet parse calls in order.

    Preconditions: ``sheets`` maps each sheet name to a ``DataFrame`` or an ``Exception`` to raise on ``parse()``.
    Postconditions: ``sheet_names`` preserves insertion order and ``parsed_sheets`` records every requested sheet name.
    """

    def __init__(self, sheets: Mapping[str, pd.DataFrame | Exception]) -> None:
        self._sheets = sheets
        self.sheet_names = list(sheets.keys())
        self.parsed_sheets: list[str] = []

    def parse(self, *, sheet_name: str) -> pd.DataFrame:
        self.parsed_sheets.append(sheet_name)
        outcome = self._sheets[sheet_name]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _install_fake_excel_file(
    monkeypatch: pytest.MonkeyPatch,
    fake_excel: _FakeExcelFile,
) -> list[object]:
    """Patch ``pandas.ExcelFile`` to return ``fake_excel`` and record each input buffer passed to it."""
    opened_sources: list[object] = []

    def fake_excel_file(path_or_buffer: object) -> _FakeExcelFile:
        opened_sources.append(path_or_buffer)
        return fake_excel

    monkeypatch.setattr("pandas.ExcelFile", fake_excel_file)
    return opened_sources


def make_file(extension: str | None, mime_type: str | None) -> File:
    """Use None when the file has no extension or MIME metadata, respectively."""
    return File(
        file_type=FileType.DOCUMENT,
        transfer_method=FileTransferMethod.LOCAL_FILE,
        reference="test_file_id",
        extension=extension,
        mime_type=mime_type,
    )


@pytest.fixture
def graph_init_params() -> InitParams:
    return build_test_graph_init_params(
        workflow_id="test_workflow",
        graph_config={},
        tenant_id="test_tenant",
        app_id="test_app",
        user_id="test_user",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
    )


@pytest.fixture
def recording_http_client() -> _RecordingHttpClient:
    return _RecordingHttpClient()


@pytest.fixture
def runtime_state() -> RuntimeState:
    return RuntimeState(
        workflow_id="test_workflow",
        variable_pool=VariablePool(),
        start_at=0.0,
    )


@pytest.fixture
def document_extractor_node(
    graph_init_params: InitParams,
    runtime_state: RuntimeState,
    recording_http_client: _RecordingHttpClient,
) -> DocumentExtractorNode:
    node_data = DocumentExtractorNodeData(
        title="Test Document Extractor",
        variable_selector=list(VARIABLE_SELECTOR),
    )
    return DocumentExtractorNode(
        node_id="test_node_id",
        data=node_data,
        init_params=graph_init_params,
        runtime_state=runtime_state,
        http_client=recording_http_client,
    )


def test_run_variable_not_found(document_extractor_node: DocumentExtractorNode) -> None:
    result = document_extractor_node._run()

    assert isinstance(result, NodeRunResult)
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error is not None
    assert "File variable not found" in result.error


def test_run_invalid_variable_type(
    document_extractor_node: DocumentExtractorNode,
    runtime_state: RuntimeState,
) -> None:
    runtime_state.variable_pool.add(
        VARIABLE_SELECTOR,
        StringVariable(value="Not an ArrayFileSegment", name="test"),
    )

    result = document_extractor_node._run()

    assert isinstance(result, NodeRunResult)
    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error is not None
    assert "is not an ArrayFileSegment" in result.error


def test_run_empty_file_list_returns_succeeded(
    document_extractor_node: DocumentExtractorNode,
    runtime_state: RuntimeState,
) -> None:
    """Empty file list should return SUCCEEDED with empty documents and ArrayStringSegment([])."""
    runtime_state.variable_pool.add(VARIABLE_SELECTOR, ArrayFileSegment(value=[]))

    result = document_extractor_node._run()

    assert isinstance(result, NodeRunResult)
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED, result.error
    assert result.process_data.get("documents") == []
    assert result.outputs["text"] == ArrayStringSegment(value=[])


def test_run_none_only_file_list_returns_succeeded(
    document_extractor_node: DocumentExtractorNode,
    runtime_state: RuntimeState,
) -> None:
    """A file list containing only None (e.g., [None]) should be filtered to [] and succeed."""
    # Preserve the legacy null-entry payload handled by the node filtering branch.
    legacy_files = ArrayFileVariable.model_construct(
        name=VARIABLE_SELECTOR[1],
        selector=VARIABLE_SELECTOR,
        value=[None],  # pyrefly: ignore[bad-argument-type] - intentional invalid legacy null-entry payload
    )
    runtime_state.variable_pool.variable_dictionary[VARIABLE_SELECTOR[0]][VARIABLE_SELECTOR[1]] = legacy_files

    result = document_extractor_node._run()

    assert isinstance(result, NodeRunResult)
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED, result.error
    assert result.process_data.get("documents") == []
    assert result.outputs["text"] == ArrayStringSegment(value=[])


@pytest.mark.parametrize(
    ("mime_type", "file_content", "expected_text", "transfer_method", "extension"),
    [
        (
            "text/plain",
            b"Hello, world!",
            ["Hello, world!"],
            FileTransferMethod.LOCAL_FILE,
            ".txt",
        ),
        (
            "application/pdf",
            b"%PDF-1.5\n%Test PDF content",
            ["Mocked PDF content"],
            FileTransferMethod.LOCAL_FILE,
            ".pdf",
        ),
        (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            b"PK\x03\x04",
            ["Mocked DOCX content"],
            FileTransferMethod.REMOTE_URL,
            "",
        ),
        (
            "text/plain",
            b"Remote content",
            ["Remote content"],
            FileTransferMethod.REMOTE_URL,
            None,
        ),
    ],
)
def test_run_extract_text(
    document_extractor_node: DocumentExtractorNode,
    runtime_state: RuntimeState,
    recording_http_client: _RecordingHttpClient,
    mime_type: str,
    file_content: bytes,
    expected_text: list[str],
    transfer_method: FileTransferMethod,
    extension: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file = File(
        file_type=FileType.DOCUMENT,
        mime_type=mime_type,
        transfer_method=transfer_method,
        reference="test_file_id" if transfer_method == FileTransferMethod.LOCAL_FILE else None,
        remote_url="https://example.com/file.txt" if transfer_method == FileTransferMethod.REMOTE_URL else None,
        extension=extension,
    )
    runtime_state.variable_pool.add(VARIABLE_SELECTOR, ArrayFileSegment(value=[file]))
    recording_http_client.response = HttpResponse(status_code=200, content=file_content)

    downloaded_files: list[File] = []

    def fake_download(target_file: File) -> bytes:
        downloaded_files.append(target_file)
        return file_content

    monkeypatch.setattr("graphon.file.file_manager.download", fake_download)

    extension_calls: list[tuple[bytes, str, UnstructuredApiConfig]] = []
    mime_calls: list[tuple[bytes, str, UnstructuredApiConfig]] = []

    def fake_extract_by_extension(
        *,
        file_content: bytes,
        file_extension: str,
        unstructured_api_config: UnstructuredApiConfig,
    ) -> str:
        extension_calls.append((file_content, file_extension, unstructured_api_config))
        return expected_text[0]

    def fake_extract_by_mime_type(
        *,
        file_content: bytes,
        mime_type: str,
        unstructured_api_config: UnstructuredApiConfig,
    ) -> str:
        mime_calls.append((file_content, mime_type, unstructured_api_config))
        return expected_text[0]

    if mime_type == "application/pdf":
        monkeypatch.setattr(
            "graphon.nodes.document_extractor.node._extract_text_by_file_extension",
            fake_extract_by_extension,
        )
    elif mime_type.startswith("application/vnd.openxmlformats"):
        monkeypatch.setattr(
            "graphon.nodes.document_extractor.node._extract_text_by_mime_type",
            fake_extract_by_mime_type,
        )

    result = document_extractor_node._run()

    assert isinstance(result, NodeRunResult)
    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED, result.error
    assert result.outputs is not None
    assert result.outputs["text"] == ArrayStringSegment(value=expected_text)

    if mime_type == "application/pdf":
        assert extension is not None
        assert extension_calls == [(file_content, extension, document_extractor_node._unstructured_api_config)]
    elif mime_type.startswith("application/vnd.openxmlformats"):
        assert mime_calls == [(file_content, mime_type, document_extractor_node._unstructured_api_config)]

    if transfer_method == FileTransferMethod.REMOTE_URL:
        assert recording_http_client.requested_urls == ["https://example.com/file.txt"]
        assert downloaded_files == []
    elif transfer_method == FileTransferMethod.LOCAL_FILE:
        assert downloaded_files == [file]
        assert recording_http_client.requested_urls == []


def test_extract_text_from_plain_text() -> None:
    text = _extract_text_from_plain_text(b"Hello, world!")
    assert text == "Hello, world!"


def test_extract_text_from_plain_text_non_utf8() -> None:
    non_utf8_content = b"Hello, world\xa9."  # \xA9 represents © in Latin-1
    with tempfile.NamedTemporaryFile(delete=True) as temp_file:
        temp_file.write(non_utf8_content)
        temp_file.seek(0)
        text = _extract_text_from_plain_text(temp_file.read())
    assert text == "Hello, world©."


def test_extract_text_from_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    text_page = _FakePdfTextPage("PDF content")
    page = _FakePdfPage(text_page)
    opened_calls: list[tuple[bytes, bool]] = []

    def fake_pdf_document(source: io.BytesIO, *, autoclose: bool = False) -> _FakePdfDocument:
        opened_calls.append((source.getvalue(), autoclose))
        return _FakePdfDocument([page])

    monkeypatch.setattr("pypdfium2.PdfDocument", fake_pdf_document)

    payload = b"%PDF-1.5\n%Test PDF content"
    text = _extract_text_from_pdf(payload)

    assert text == "PDF content"
    assert opened_calls == [(payload, True)]
    assert text_page.closed is True
    assert page.closed is True


def test_extract_text_from_docx() -> None:
    document = Document()
    document.add_paragraph("Paragraph 1")
    document.add_paragraph("Paragraph 2")
    content = io.BytesIO()
    document.save(content)

    text = _extract_text_from_docx(content.getvalue())
    assert text == "Paragraph 1\nParagraph 2"


def test_node_type(document_extractor_node: DocumentExtractorNode) -> None:
    assert document_extractor_node.node_type == BuiltinNodeTypes.DOCUMENT_EXTRACTOR


def test_extract_text_from_excel_single_sheet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test extracting text from Excel file with single sheet and multiline content."""
    data = {"Name\nwith\nnewline": ["John\nDoe", "Jane\nSmith"], "Age": [25, 30]}
    df = pd.DataFrame(data)
    fake_excel = _FakeExcelFile({"Sheet1": df})
    _install_fake_excel_file(monkeypatch, fake_excel)

    file_content = b"fake_excel_content"
    result = _extract_text_from_excel(file_content)
    expected_manual = "| Name with newline | Age |\n| ----------------- | --- |\n\
| John Doe | 25 |\n| Jane Smith | 30 |\n\n"

    assert expected_manual == result
    assert fake_excel.parsed_sheets == ["Sheet1"]


def test_extract_text_from_excel_multiple_sheets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test extracting text from Excel file with multiple sheets and multiline content."""
    data1 = {"Product\nName": ["Apple\nRed", "Banana\nYellow"], "Price": [1.50, 0.99]}
    df1 = pd.DataFrame(data1)

    data2 = {"City\nName": ["New\nYork", "Los\nAngeles"], "Population": [8000000, 3900000]}
    df2 = pd.DataFrame(data2)

    fake_excel = _FakeExcelFile({"Products": df1, "Cities": df2})
    _install_fake_excel_file(monkeypatch, fake_excel)

    file_content = b"fake_excel_content_multiple_sheets"
    result = _extract_text_from_excel(file_content)

    expected_manual1 = "| Product Name | Price |\n| ------------ | ----- |\n\
| Apple Red | 1.5 |\n| Banana Yellow | 0.99 |\n\n"
    expected_manual2 = "| City Name | Population |\n| --------- | ---------- |\n\
| New York | 8000000 |\n| Los Angeles | 3900000 |\n\n"

    assert expected_manual1 in result
    assert expected_manual2 in result
    assert fake_excel.parsed_sheets == ["Products", "Cities"]


def test_extract_text_from_excel_empty_sheets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test extracting text from Excel file with empty sheets."""
    df = pd.DataFrame()
    fake_excel = _FakeExcelFile({"EmptySheet": df})
    _install_fake_excel_file(monkeypatch, fake_excel)

    file_content = b"fake_excel_empty_content"
    result = _extract_text_from_excel(file_content)

    expected = "|  |\n|  |\n\n"
    assert result == expected
    assert fake_excel.parsed_sheets == ["EmptySheet"]


def test_extract_text_from_excel_sheet_parse_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test handling of sheet parsing errors - should continue with other sheets."""
    data = {"Data": ["Test"], "Value": [123]}
    df = pd.DataFrame(data)
    fake_excel = _FakeExcelFile({"GoodSheet": df, "BadSheet": TypeError("Parse error")})
    _install_fake_excel_file(monkeypatch, fake_excel)

    file_content = b"fake_excel_mixed_content"
    result = _extract_text_from_excel(file_content)

    expected_manual = "| Data | Value |\n| ---- | ----- |\n| Test | 123 |\n\n"

    assert expected_manual == result
    assert fake_excel.parsed_sheets == ["GoodSheet", "BadSheet"]


def test_extract_text_from_excel_io_bytesio_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that BytesIO is properly used with the file content."""
    data = {"Test": [1], "Data": ["A"]}
    df = pd.DataFrame(data)
    fake_excel = _FakeExcelFile({"TestSheet": df})
    opened_sources = _install_fake_excel_file(monkeypatch, fake_excel)

    file_content = b"test_excel_bytes"
    result = _extract_text_from_excel(file_content)

    assert len(opened_sources) == 1
    call_arg = opened_sources[0]
    assert isinstance(call_arg, io.BytesIO)
    assert call_arg.getvalue() == file_content

    expected_manual = "| Test | Data |\n| ---- | ---- |\n| 1 | A |\n\n"
    assert expected_manual == result


def test_extract_text_from_excel_all_sheets_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test when all sheets fail to parse - should return empty string."""
    fake_excel = _FakeExcelFile({"BadSheet1": TypeError("Error 1"), "BadSheet2": TypeError("Error 2")})
    _install_fake_excel_file(monkeypatch, fake_excel)

    file_content = b"fake_excel_all_bad_sheets"
    result = _extract_text_from_excel(file_content)

    assert result == ""
    assert fake_excel.parsed_sheets == ["BadSheet1", "BadSheet2"]


def test_extract_text_from_excel_wraps_workbook_open_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_broken_workbook(_source: object) -> object:
        raise RuntimeError("broken workbook")

    monkeypatch.setattr("pandas.ExcelFile", raise_broken_workbook)

    with pytest.raises(TextExtractionError, match="Failed to extract text from Excel file: broken workbook"):
        _extract_text_from_excel(b"broken")


def test_extract_text_from_excel_numeric_type_column(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test extracting text from Excel file with numeric column names."""
    data: dict[int | float, list[str]] = {1: ["Test"], 1.1: ["Test"]}
    df = pd.DataFrame(data)
    fake_excel = _FakeExcelFile({"Sheet1": df})
    _install_fake_excel_file(monkeypatch, fake_excel)

    file_content = b"fake_excel_content"
    result = _extract_text_from_excel(file_content)

    expected_manual = "| 1.0 | 1.1 |\n| --- | --- |\n| Test | Test |\n\n"

    assert expected_manual == result


@pytest.mark.parametrize(
    ("extension", "mime_type", "route_label"),
    [
        (".odt", "text/plain", "extension"),
        (None, "application/vnd.oasis.opendocument.text", "mime_type"),
    ],
)
def test_extract_text_from_file_routes_odt_inputs_to_graphon_odt_extractor(
    document_extractor_node: DocumentExtractorNode,
    extension: str | None,
    mime_type: str,
    route_label: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file = make_file(extension, mime_type)

    document = OdfDocument()
    document.body.append(Paragraph(f"extracted through {route_label}"))
    content = io.BytesIO()
    document.save(content)
    payload = content.getvalue()

    download_calls: list[tuple[HttpClientProtocol, File]] = []

    def fake_download_content(http_client: HttpClientProtocol, target_file: File) -> bytes:
        download_calls.append((http_client, target_file))
        return payload

    monkeypatch.setattr("graphon.nodes.document_extractor.node._download_file_content", fake_download_content)

    text = _extract_text_from_file(
        document_extractor_node.http_client,
        file,
        unstructured_api_config=document_extractor_node._unstructured_api_config,
    )

    assert text.strip() == f"extracted through {route_label}"
    assert download_calls == [(document_extractor_node.http_client, file)]


@pytest.mark.parametrize(
    ("extension", "mime_type"),
    [
        (".xlsx", "text/plain"),
        (None, "application/vnd.ms-excel"),
    ],
)
def test_extract_text_from_file_routes_excel_inputs(
    document_extractor_node: DocumentExtractorNode,
    extension: str | None,
    mime_type: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file = make_file(extension, mime_type)

    def fake_download_content(_http_client: HttpClientProtocol, _target_file: File) -> bytes:
        return b"excel"

    monkeypatch.setattr("graphon.nodes.document_extractor.node._download_file_content", fake_download_content)

    if extension:
        extension_calls: list[tuple[bytes, str, UnstructuredApiConfig]] = []

        def fake_extract_by_extension(
            *,
            file_content: bytes,
            file_extension: str,
            unstructured_api_config: UnstructuredApiConfig,
        ) -> str:
            extension_calls.append((file_content, file_extension, unstructured_api_config))
            return "excel text"

        monkeypatch.setattr(
            "graphon.nodes.document_extractor.node._extract_text_by_file_extension",
            fake_extract_by_extension,
        )
        result = _extract_text_from_file(
            document_extractor_node.http_client,
            file,
            unstructured_api_config=document_extractor_node._unstructured_api_config,
        )
        assert extension_calls == [(b"excel", extension, document_extractor_node._unstructured_api_config)]
    else:
        mime_calls: list[tuple[bytes, str, UnstructuredApiConfig]] = []

        def fake_extract_by_mime_type(
            *,
            file_content: bytes,
            mime_type: str,
            unstructured_api_config: UnstructuredApiConfig,
        ) -> str:
            mime_calls.append((file_content, mime_type, unstructured_api_config))
            return "excel text"

        monkeypatch.setattr(
            "graphon.nodes.document_extractor.node._extract_text_by_mime_type",
            fake_extract_by_mime_type,
        )
        result = _extract_text_from_file(
            document_extractor_node.http_client,
            file,
            unstructured_api_config=document_extractor_node._unstructured_api_config,
        )
        assert mime_calls == [(b"excel", mime_type, document_extractor_node._unstructured_api_config)]

    assert result == "excel text"


def test_extract_text_from_file_rejects_missing_extension_and_mime_type(
    document_extractor_node: DocumentExtractorNode,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file = make_file(None, None)

    def fake_download_content(_http_client: HttpClientProtocol, _target_file: File) -> bytes:
        return b"unknown"

    monkeypatch.setattr("graphon.nodes.document_extractor.node._download_file_content", fake_download_content)

    with pytest.raises(UnsupportedFileTypeError, match="Unable to determine file type"):
        _extract_text_from_file(
            document_extractor_node.http_client,
            file,
            unstructured_api_config=document_extractor_node._unstructured_api_config,
        )


def test_run_list_file_extraction_error_returns_failed(
    document_extractor_node: DocumentExtractorNode,
    runtime_state: RuntimeState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file_list = ArrayFileSegment(value=[make_file(".txt", "text/plain")])
    runtime_state.variable_pool.add(VARIABLE_SELECTOR, file_list)

    def fail_extract(
        _http_client: HttpClientProtocol,
        _file: File,
        *,
        unstructured_api_config: UnstructuredApiConfig,
    ) -> str:
        del unstructured_api_config
        raise TextExtractionError("bad file")

    monkeypatch.setattr("graphon.nodes.document_extractor.node._extract_text_from_file", fail_extract)

    result = document_extractor_node._run()

    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == "bad file"


def test_run_single_file_segment_extraction_error_returns_failed(
    document_extractor_node: DocumentExtractorNode,
    runtime_state: RuntimeState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file_segment = FileSegment(value=make_file(".txt", "text/plain"))
    runtime_state.variable_pool.add(VARIABLE_SELECTOR, file_segment)

    def fail_extract(
        _http_client: HttpClientProtocol,
        _file: File,
        *,
        unstructured_api_config: UnstructuredApiConfig,
    ) -> str:
        del unstructured_api_config
        raise TextExtractionError("single file failed")

    monkeypatch.setattr("graphon.nodes.document_extractor.node._extract_text_from_file", fail_extract)

    result = document_extractor_node._run()

    assert result.status == WorkflowNodeExecutionStatus.FAILED
    assert result.error == "single file failed"


def test_run_single_file_segment_returns_string_output(
    document_extractor_node: DocumentExtractorNode,
    runtime_state: RuntimeState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file_segment = FileSegment(value=make_file(".txt", "text/plain"))
    runtime_state.variable_pool.add(VARIABLE_SELECTOR, file_segment)

    def return_single_file_text(
        _http_client: HttpClientProtocol,
        _file: File,
        *,
        unstructured_api_config: UnstructuredApiConfig,
    ) -> str:
        del unstructured_api_config
        return "single file text"

    monkeypatch.setattr("graphon.nodes.document_extractor.node._extract_text_from_file", return_single_file_text)

    result = document_extractor_node._run()

    assert result.status == WorkflowNodeExecutionStatus.SUCCEEDED
    assert result.outputs == {"text": "single file text"}


def _make_docx_zip(use_backslash: bool) -> bytes:
    """Helper to build a minimal in-memory DOCX zip.

    When use_backslash=True the ZIP entry names use backslash separators
    (as produced by Evernote on Windows), otherwise forward slashes are used.
    """
    sep = "\\" if use_backslash else "/"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", b"<Types/>")
        zf.writestr(f"_rels{sep}.rels", b"<Relationships/>")
        zf.writestr(f"word{sep}document.xml", b"<w:document/>")
        zf.writestr(f"word{sep}_rels{sep}document.xml.rels", b"<Relationships/>")
    return buf.getvalue()


def test_normalize_docx_zip_replaces_backslashes() -> None:
    """ZIP entries with backslash separators must be rewritten to forward slashes."""
    malformed = _make_docx_zip(use_backslash=True)
    fixed = _normalize_docx_zip(malformed)

    with zipfile.ZipFile(io.BytesIO(fixed)) as zf:
        names = zf.namelist()

    assert "word/document.xml" in names
    assert "word/_rels/document.xml.rels" in names
    # No entry should contain a backslash after normalization
    assert all("\\" not in name for name in names)


def test_normalize_docx_zip_leaves_forward_slash_unchanged() -> None:
    """ZIP entries that already use forward slashes must not be modified."""
    normal = _make_docx_zip(use_backslash=False)
    fixed = _normalize_docx_zip(normal)

    with zipfile.ZipFile(io.BytesIO(fixed)) as zf:
        names = zf.namelist()

    assert "word/document.xml" in names
    assert "word/_rels/document.xml.rels" in names


def test_normalize_docx_zip_returns_original_on_bad_zip() -> None:
    """Non-zip bytes must be returned as-is without raising."""
    garbage = b"not a zip file at all"
    result = _normalize_docx_zip(garbage)
    assert result == garbage
