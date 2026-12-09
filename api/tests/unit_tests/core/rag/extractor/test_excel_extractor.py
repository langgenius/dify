from collections.abc import Iterator, Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Protocol, runtime_checkable

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.cell import Cell, MergedCell
from openpyxl.cell.rich_text import CellRichText
from openpyxl.drawing.image import Image as WorksheetImage
from openpyxl.drawing.spreadsheet_drawing import OneCellAnchor
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula
from openpyxl.worksheet.worksheet import Worksheet
from PIL import Image

import core.rag.extractor.excel_extractor as excel_module
from core.rag.extractor.excel_extractor import ExcelExtractor
from services.extraction.contracts import ExtractedImage, ImageReference


def _workbook_with_rows(rows: Sequence[tuple[str | int | None, ...]] = ()) -> tuple[Workbook, Worksheet]:
    """Create an in-memory workbook with the supplied rows on its first sheet."""
    workbook = Workbook()
    sheet = workbook.active
    assert isinstance(sheet, Worksheet)
    sheet.title = "Data"
    for row in rows:
        sheet.append(row)
    return workbook, sheet


def _png_bytes() -> bytes:
    """Generate a valid small PNG for embedding in the workbook."""
    with BytesIO() as buffer, Image.new("RGB", (2, 2), color="blue") as image:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def _add_png(sheet: Worksheet, data: bytes, anchor: str) -> None:
    """Attach a fresh image at the supplied cell; saving consumes its byte stream."""
    sheet.add_image(WorksheetImage(BytesIO(data)), anchor)


class _RecordingImageWriter:
    """Record writer calls and hand back a distinct preview URL per upload."""

    def __init__(self) -> None:
        self.calls: list[ExtractedImage] = []

    def write(self, image: ExtractedImage) -> ImageReference:
        self.calls.append(image)
        return ImageReference(preview_url=f"http://files.local/files/image-{len(self.calls)}/file-preview")


type _WorkbookSheet = Worksheet | _FailingRowSheet


class _WorkbookShim:
    """Stand in for the loaded workbook so tests can substitute sheets and assert closing.

    Invariant: the extractor only touches ``sheetnames``, item access and ``close``,
    so forwarding those to the substituted state preserves the real load behavior.
    """

    def __init__(self, sheets: dict[str, _WorkbookSheet]) -> None:
        self._sheets = sheets
        self.sheetnames: list[str] = list(sheets.keys())
        self.closed = False

    def __getitem__(self, key: str) -> _WorkbookSheet:
        return self._sheets[key]

    def close(self) -> None:
        self.closed = True


def _shim_for_workbook(workbook: Workbook) -> _WorkbookShim:
    """Wrap a real workbook so tests keep real sheets while asserting ``close``."""
    return _WorkbookShim({sheet.title: sheet for sheet in workbook.worksheets})


class _ReplayableImage:
    """Wrap a worksheet image so its bytes stay re-readable across extractions.

    Invariant: anchor and format come from the loaded image; ``_data`` replays the
    original payload because openpyxl closes the underlying stream after first read.
    """

    def __init__(self, image: WorksheetImage, data: bytes) -> None:
        anchor = image.anchor
        assert isinstance(anchor, OneCellAnchor)
        self.anchor = anchor
        self.format = image.format
        self._data_bytes = data

    def _data(self) -> bytes:
        return self._data_bytes


type _RowEntry = (
    Cell
    | MergedCell
    | str
    | int
    | float
    | bool
    | Decimal
    | date
    | datetime
    | time
    | timedelta
    | CellRichText
    | ArrayFormula
    | DataTableFormula
    | None
)


@runtime_checkable
class _WorksheetImages(Protocol):
    """Image collection provided by a non-read-only openpyxl worksheet."""

    @property
    def _images(self) -> Sequence[WorksheetImage]: ...


class _FailingRowSheet:
    """Wrap a real worksheet whose data rows raise on the second extraction attempt.

    Invariant: ``values_only`` iteration stays intact because the header scan needs it;
    only cell-bearing iteration fails, mirroring a mid-extraction storage fault.
    """

    def __init__(self, sheet: Worksheet, image_data: bytes) -> None:
        self._sheet = sheet
        assert isinstance(sheet, _WorksheetImages)
        self._images = [_ReplayableImage(image, image_data) for image in sheet._images]
        self._data_row_calls = 0

    def iter_rows(
        self,
        min_row: int = 1,
        max_row: int | None = None,
        max_col: int | None = None,
        values_only: bool = False,
    ) -> Iterator[tuple[_RowEntry, ...]]:
        if values_only:
            yield from self._sheet.iter_rows(min_row=min_row, max_row=max_row, max_col=max_col, values_only=True)
            return
        self._data_row_calls += 1
        if self._data_row_calls == 1:
            yield from self._sheet.iter_rows(min_row=min_row, max_row=max_row, max_col=max_col, values_only=False)
            return
        raise RuntimeError("row extraction failed")


class TestExcelExtractor:
    def test_extract_xlsx_with_hyperlinks_and_sheet_skip(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        workbook, sheet = _workbook_with_rows([("Name", "Link"), ("Alice", "Doc"), (None, 123)])
        sheet["B2"].hyperlink = "https://example.com/doc"
        sheet["A4"].number_format = "@"
        workbook.create_sheet("Empty")
        path = tmp_path / "sample.xlsx"
        workbook.save(path)
        closed_workbooks: list[Workbook] = []
        close = Workbook.close

        def record_close(loaded_workbook: Workbook) -> None:
            close(loaded_workbook)
            closed_workbooks.append(loaded_workbook)

        monkeypatch.setattr(Workbook, "close", record_close)

        docs = ExcelExtractor(str(path)).extract()

        assert len(closed_workbooks) == 1
        assert closed_workbooks[0].sheetnames == ["Data", "Empty"]
        assert len(docs) == 2
        assert docs[0].page_content == '"Name":"Alice";"Link":"[Doc](https://example.com/doc)"'
        assert docs[1].page_content == '"Name":"";"Link":"123"'
        assert all(doc.metadata["source"] == str(path) for doc in docs)

    def test_extract_xlsx_turns_embedded_images_into_markdown_links(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        image_bytes = _png_bytes()
        workbook, sheet = _workbook_with_rows([("Question", "Answer", "Image"), ("Q1", "A1"), ("Q2", "A2")])
        _add_png(sheet, image_bytes, "C2")
        _add_png(sheet, image_bytes, "C2")
        path = tmp_path / "sample.xlsx"
        workbook.save(path)
        tracked = _shim_for_workbook(load_workbook(path, data_only=True))
        monkeypatch.setattr(excel_module, "load_workbook", lambda *_args, **_kwargs: tracked)
        writer = _RecordingImageWriter()

        extractor = ExcelExtractor(str(path), image_writer=writer)
        docs = extractor.extract()

        assert tracked.closed is True
        assert len(docs) == 2
        # Duplicate images at the same anchor share one upload within the extraction.
        assert len(writer.calls) == 1
        assert writer.calls == [ExtractedImage(content=image_bytes, extension="png", mime_type="image/png")]
        assert docs[0].page_content == (
            '"Question":"Q1";"Answer":"A1";'
            '"Image":"![image](http://files.local/files/image-1/file-preview) '
            '![image](http://files.local/files/image-1/file-preview)"'
        )
        assert docs[1].page_content == '"Question":"Q2";"Answer":"A2";"Image":""'

    def test_extract_xlsx_keeps_rows_with_only_embedded_images(self, tmp_path: Path) -> None:
        image_bytes = _png_bytes()
        workbook, sheet = _workbook_with_rows([("Question", "Answer", "Image")])
        # Drawings alone do not increase the worksheet's cell-based row range.
        sheet["C2"].number_format = "@"
        _add_png(sheet, image_bytes, "C2")
        path = tmp_path / "sample.xlsx"
        workbook.save(path)
        readback = load_workbook(path, data_only=True)
        try:
            assert readback["Data"].max_row == 2
            assert readback["Data"]["C2"].value is None
        finally:
            readback.close()
        writer = _RecordingImageWriter()

        extractor = ExcelExtractor(str(path), image_writer=writer)
        docs = extractor.extract()

        assert len(docs) == 1
        assert docs[0].page_content == (
            '"Question":"";"Answer":"";"Image":"![image](http://files.local/files/image-1/file-preview)"'
        )
        assert writer.calls == [ExtractedImage(content=image_bytes, extension="png", mime_type="image/png")]

    def test_each_excel_extraction_invokes_writer_for_its_embedded_image(self, tmp_path: Path) -> None:
        image_bytes = _png_bytes()
        workbook, sheet = _workbook_with_rows([("Question", "Answer", "Image"), ("Q1", "A1")])
        _add_png(sheet, image_bytes, "C2")
        path = tmp_path / "sample.xlsx"
        workbook.save(path)
        writer = _RecordingImageWriter()

        extractor = ExcelExtractor(str(path), image_writer=writer)
        first_docs = extractor.extract()
        second_docs = extractor.extract()

        # Each extraction owns its uploads: the writer is invoked once per extraction.
        assert writer.calls == [
            ExtractedImage(content=image_bytes, extension="png", mime_type="image/png"),
            ExtractedImage(content=image_bytes, extension="png", mime_type="image/png"),
        ]
        assert first_docs[0].page_content == (
            '"Question":"Q1";"Answer":"A1";"Image":"![image](http://files.local/files/image-1/file-preview)"'
        )
        assert second_docs[0].page_content == (
            '"Question":"Q1";"Answer":"A1";"Image":"![image](http://files.local/files/image-2/file-preview)"'
        )

    def test_image_writer_failure_propagates(self, tmp_path: Path) -> None:
        image_bytes = _png_bytes()
        workbook, sheet = _workbook_with_rows([("Question", "Image"), ("Q1", None)])
        _add_png(sheet, image_bytes, "B2")
        path = tmp_path / "sample.xlsx"
        workbook.save(path)

        class FailingWriter:
            def write(self, image: ExtractedImage) -> ImageReference:
                raise RuntimeError("storage response lost")

        extractor = ExcelExtractor(str(path), image_writer=FailingWriter())

        with pytest.raises(RuntimeError, match="storage response lost"):
            extractor.extract()

    def test_failed_excel_extraction_leaves_cleanup_to_the_image_writer_owner(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        image_bytes = _png_bytes()
        workbook, sheet = _workbook_with_rows([("Question", "Image"), ("Q1", None)])
        _add_png(sheet, image_bytes, "B2")
        path = tmp_path / "sample.xlsx"
        workbook.save(path)
        real_workbook = load_workbook(path, data_only=True)
        shim = _WorkbookShim({"Data": _FailingRowSheet(real_workbook["Data"], image_bytes)})
        monkeypatch.setattr(excel_module, "load_workbook", lambda *_args, **_kwargs: shim)
        writer = _RecordingImageWriter()

        extractor = ExcelExtractor(str(path), image_writer=writer)
        extractor.extract()

        with pytest.raises(RuntimeError, match="row extraction failed"):
            extractor.extract()

        # The image was written before row iteration failed in the second extraction.
        assert writer.calls == [
            ExtractedImage(content=image_bytes, extension="png", mime_type="image/png"),
            ExtractedImage(content=image_bytes, extension="png", mime_type="image/png"),
        ]

    def test_excel_text_only_extraction_skips_embedded_image_persistence(self, tmp_path: Path) -> None:
        image_bytes = _png_bytes()
        workbook, sheet = _workbook_with_rows([("Question", "Image"), ("Q1", None)])
        _add_png(sheet, image_bytes, "B2")
        path = tmp_path / "sample.xlsx"
        workbook.save(path)

        extractor = ExcelExtractor(str(path))

        documents = extractor.extract()

        assert documents[0].page_content == '"Question":"Q1";"Image":""'

    def test_extract_xls_path(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class FakeExcelFile:
            sheet_names = ["Sheet1"]

            def parse(self, sheet_name: str) -> pd.DataFrame:
                assert sheet_name == "Sheet1"
                return pd.DataFrame([{"A": "x", "B": 1}, {"A": None, "B": None}])

        monkeypatch.setattr(pd, "ExcelFile", lambda path, engine=None: FakeExcelFile())

        extractor = ExcelExtractor("/tmp/sample.xls")
        docs = extractor.extract()

        assert len(docs) == 1
        assert docs[0].page_content == '"A":"x";"B":"1.0"'
        assert docs[0].metadata == {"source": "/tmp/sample.xls"}

    def test_extract_xls_escapes_double_quotes_like_xlsx(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class FakeExcelFile:
            sheet_names = ["Sheet1"]

            def parse(self, sheet_name: str) -> pd.DataFrame:
                return pd.DataFrame([{"note": 'he said "hi"', "plain": "text"}])

        monkeypatch.setattr(pd, "ExcelFile", lambda path, engine=None: FakeExcelFile())

        extractor = ExcelExtractor("/tmp/sample.xls")
        docs = extractor.extract()

        assert len(docs) == 1
        assert docs[0].page_content == '"note":"he said \\"hi\\"";"plain":"text"'

    def test_extract_unsupported_extension_raises(self) -> None:
        extractor = ExcelExtractor("/tmp/sample.txt")

        with pytest.raises(ValueError, match="Unsupported file extension"):
            extractor.extract()

    def test_find_header_and_columns_prefers_first_row_with_two_columns(self) -> None:
        _, sheet = _workbook_with_rows([(None, None, None), ("A", "B", None), ("X", None, None)])
        extractor = ExcelExtractor("dummy.xlsx")

        header_row_idx, column_map, max_col_idx = extractor._find_header_and_columns(sheet)

        assert header_row_idx == 2
        assert column_map == {0: "A", 1: "B"}
        assert max_col_idx == 2

    def test_find_header_and_columns_fallback_and_empty_case(self) -> None:
        extractor = ExcelExtractor("dummy.xlsx")

        _, fallback_sheet = _workbook_with_rows([("Only", None), (None, "Second")])
        row_idx, column_map, max_col_idx = extractor._find_header_and_columns(fallback_sheet)
        assert row_idx == 1
        assert column_map == {0: "Only"}
        assert max_col_idx == 1

        _, empty_sheet = _workbook_with_rows()
        assert extractor._find_header_and_columns(empty_sheet) == (0, {}, 0)
