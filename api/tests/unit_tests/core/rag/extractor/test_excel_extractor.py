from collections.abc import Iterator, Sequence
from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image as WorksheetImage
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


def _pin_image_bytes(workbook: Workbook, image_data: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the bytes of already-loaded images readable across repeated extractions.

    Precondition: ``workbook`` comes from a non read-only ``load_workbook``, and every image the
    extraction is meant to see has already been parsed onto its worksheet.

    Postcondition: ``_data()`` returns ``image_data`` on every call, while each image keeps the
    anchor and format openpyxl parsed, because only ``_data`` is replaced.

    Invariant: all images are pinned to the same bytes, so a workbook used with this helper must
    embed one identical payload per sheet. Differing payloads would collapse the content hash the
    extractor uses for de-duplication and hide a real difference.
    """
    for worksheet in workbook.worksheets:
        # openpyxl keeps the images it parsed on a private worksheet slot.
        images = getattr(worksheet, "_images", ())  # guard-ignore: no-new-getattr -- openpyxl slot
        for image in images:
            monkeypatch.setattr(image, "_data", lambda: image_data)


def _fail_on_second_row_scan(worksheet: Worksheet, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make cell-bearing row iteration raise on its second pass, mirroring a storage fault.

    Precondition: ``worksheet`` is a real worksheet, and the patch is installed before the first
    ``extract()`` call so that every scan in the test observes the same counter.

    Postcondition: the first cell-bearing scan returns real rows, the second raises
    ``RuntimeError("row extraction failed")``, and ``values_only`` scans never fail because the
    header probe depends on them. The failure surfaces when the scan is requested rather than on
    the first ``next()``, which the extractor cannot tell apart: it consumes the iterator
    immediately inside the same ``try`` block.

    Invariant: the running counter is private to the patched attribute, so the real worksheet keeps
    its own iteration state untouched.
    """
    real_iter_rows = worksheet.iter_rows
    scans = 0

    def iter_rows(
        min_row: int | None = None,
        max_row: int | None = None,
        min_col: int | None = None,
        max_col: int | None = None,
        values_only: bool = False,
    ) -> Iterator[tuple[object, ...]]:
        nonlocal scans
        if values_only:
            return real_iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col, values_only=True)
        scans += 1
        if scans == 1:
            return real_iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col, values_only=False)
        raise RuntimeError("row extraction failed")

    monkeypatch.setattr(worksheet, "iter_rows", iter_rows)


class TestExcelExtractor:
    def test_extract_xlsx_with_hyperlinks_and_sheet_skip(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        workbook, sheet = _workbook_with_rows([("Name", "Link"), ("Alice", "Doc"), (None, 123)])
        sheet["B2"].hyperlink = "https://example.com/doc"
        sheet["A4"].number_format = "@"
        workbook.create_sheet("Empty")
        path = tmp_path / "sample.xlsx"
        workbook.save(path)
        loaded = load_workbook(path, data_only=True)
        closed: list[bool] = []
        monkeypatch.setattr(loaded, "close", lambda: closed.append(True))
        monkeypatch.setattr(excel_module, "load_workbook", lambda *_args, **_kwargs: loaded)

        docs = ExcelExtractor(str(path)).extract()

        assert closed == [True]
        assert loaded.sheetnames == ["Data", "Empty"]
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
        loaded = load_workbook(path, data_only=True)
        closed: list[bool] = []
        monkeypatch.setattr(loaded, "close", lambda: closed.append(True))
        monkeypatch.setattr(excel_module, "load_workbook", lambda *_args, **_kwargs: loaded)
        writer = _RecordingImageWriter()

        extractor = ExcelExtractor(str(path), image_writer=writer)
        docs = extractor.extract()

        assert closed == [True]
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
        loaded = load_workbook(path, data_only=True)
        _pin_image_bytes(loaded, image_bytes, monkeypatch)
        _fail_on_second_row_scan(loaded["Data"], monkeypatch)
        monkeypatch.setattr(excel_module, "load_workbook", lambda *_args, **_kwargs: loaded)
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

    def test_extract_xls_preserves_stored_text_cells(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Regression test: pandas applies numeric dtype inference when parsing legacy
        # .xls files, rewriting stored text cells such as "00123" or "1e3" into
        # 123 / 1000.0. The extractor must restore the original text via xlrd's
        # stored cell types.
        import xlrd

        class FakeSheet:
            nrows = 3
            ncols = 5
            _types = [
                [xlrd.XL_CELL_TEXT] * 5,
                [xlrd.XL_CELL_TEXT, xlrd.XL_CELL_TEXT, xlrd.XL_CELL_TEXT, xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_TEXT],
                [xlrd.XL_CELL_TEXT, xlrd.XL_CELL_TEXT, xlrd.XL_CELL_TEXT, xlrd.XL_CELL_NUMBER, xlrd.XL_CELL_TEXT],
            ]
            _values = [
                ["Code", "ScientificText", "DecimalText", "Quantity", "Note"],
                ["00123", "1e3", "01.20", 7.0, 'he said "hi"'],
                ["00456", "2e3", "03.40", 9.0, "second"],
            ]

            def cell_type(self, row: int, col: int) -> int:
                return self._types[row][col]

            def cell_value(self, row: int, col: int) -> str | float:
                return self._values[row][col]

        class FakeBook:
            def sheet_by_name(self, name: str | int) -> FakeSheet:
                assert name == "Sheet1"
                return FakeSheet()

        class FakeExcelFile:
            sheet_names = ["Sheet1"]
            book = FakeBook()

            def parse(self, sheet_name: str | int) -> pd.DataFrame:
                assert sheet_name == "Sheet1"
                # Mirrors pandas' numeric dtype inference on a real legacy .xls.
                return pd.DataFrame(
                    [
                        {
                            "Code": 123,
                            "ScientificText": 1000.0,
                            "DecimalText": 1.2,
                            "Quantity": 7,
                            "Note": 'he said "hi"',
                        },
                        {"Code": 456, "ScientificText": 2000.0, "DecimalText": 3.4, "Quantity": 9, "Note": "second"},
                    ]
                )

        monkeypatch.setattr(pd, "ExcelFile", lambda path, engine=None: FakeExcelFile())

        extractor = ExcelExtractor("/tmp/sample.xls")
        docs = extractor.extract()

        assert len(docs) == 2
        assert (
            docs[0].page_content
            == '"Code":"00123";"ScientificText":"1e3";"DecimalText":"01.20";"Quantity":"7";"Note":"he said \\"hi\\""'
        )
        assert (
            docs[1].page_content
            == '"Code":"00456";"ScientificText":"2e3";"DecimalText":"03.40";"Quantity":"9";"Note":"second"'
        )
        assert all(doc.metadata == {"source": "/tmp/sample.xls"} for doc in docs)

    def test_extract_xls_stored_text_cells_with_numpy_integer_index(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The row label from iterrows() may be a numpy integer rather than a plain int;
        # the stored-text override must still apply.
        import numpy as np
        import xlrd

        class FakeSheet:
            nrows = 2
            ncols = 1

            def cell_type(self, row: int, col: int) -> int:
                return xlrd.XL_CELL_TEXT

            def cell_value(self, row: int, col: int) -> str:
                return ["Code", "00123"][row]

        class FakeBook:
            def sheet_by_name(self, name: str | int) -> FakeSheet:
                return FakeSheet()

        class FakeExcelFile:
            sheet_names = ["Sheet1"]
            book = FakeBook()

            def parse(self, sheet_name: str | int) -> pd.DataFrame:
                return pd.DataFrame({"Code": [123]}, index=pd.Index([np.int64(0)], dtype=object))

        monkeypatch.setattr(pd, "ExcelFile", lambda path, engine=None: FakeExcelFile())

        df = FakeExcelFile().parse("Sheet1")
        assert type(next(df.iterrows())[0]) is np.int64

        docs = ExcelExtractor("/tmp/sample.xls").extract()

        assert [doc.page_content for doc in docs] == ['"Code":"00123"']

    def test_extract_xls_without_xlrd_book_keeps_legacy_behavior(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # A mocked ExcelFile without a .book attribute (no xlrd workbook) must not
        # change existing behavior.
        class FakeExcelFile:
            sheet_names = ["Sheet1"]

            def parse(self, sheet_name: str | int) -> pd.DataFrame:
                return pd.DataFrame([{"A": "x", "B": 1}])

        assert not hasattr(FakeExcelFile(), "book")
        monkeypatch.setattr(pd, "ExcelFile", lambda path, engine=None: FakeExcelFile())

        extractor = ExcelExtractor("/tmp/sample.xls")
        docs = extractor.extract()

        assert len(docs) == 1
        assert docs[0].page_content == '"A":"x";"B":"1"'

    def test_extract_xls_preserves_numeric_looking_text(self) -> None:
        # Real BIFF cells are needed here: a mocked DataFrame cannot expose pandas' type inference.
        # Fixture and tests contributed by PointerL; native-value expectations follow
        # this PR's stored-type approach (native values keep their baseline serialized
        # form: Quantity stays 7/9, Amount 7.0, Enabled 1.0/0.0).
        file_path = Path(__file__).resolve().parents[4] / "fixtures" / "rag" / "text_identifiers.xls"

        docs = ExcelExtractor(str(file_path)).extract()

        assert [doc.page_content for doc in docs[:2]] == [
            '"Code":"00123";"ScientificText":"1e3";"DecimalText":"01.20";"Quantity":"7";"Note":"he said \\"hi\\""',
            '"Code":"00456";"ScientificText":"2e3";"DecimalText":"03.40";"Quantity":"9";"Note":"second"',
        ]
        assert all(doc.metadata == {"source": str(file_path)} for doc in docs)

    def test_extract_xls_preserves_native_values_and_skips_empty_rows(self) -> None:
        file_path = Path(__file__).resolve().parents[4] / "fixtures" / "rag" / "text_identifiers.xls"

        docs = ExcelExtractor(str(file_path)).extract()

        assert len(docs) == 4
        assert [doc.page_content for doc in docs[2:]] == [
            '"Amount":"7.0";"Enabled":"1.0";"Date":"2026-01-02 00:00:00";"Note":"he said \\"hi\\""',
            '"Amount":"2.5";"Enabled":"0.0";"Date":"2026-03-04 05:06:07";"Note":"plain"',
        ]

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
