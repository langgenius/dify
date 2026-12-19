"""Primarily used for testing merged cell scenarios"""

from __future__ import annotations

import io
import logging
import os
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, Protocol, cast

import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.opc.rel import _Relationship
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from httpx import Response

import core.rag.extractor.word_extractor as we
from core.rag.extractor.word_extractor import WordExtractor
from services.extraction.contracts import ExtractedImage, ImageReference


class _TextOxmlElement(Protocol):
    text: str | None


@dataclass
class _CloseRecorder:
    result: object | None = None
    close_calls: int = 0

    def close(self) -> object | None:
        self.close_calls += 1
        return self.result


class _ImageWriter:
    def __init__(self, *, fail_after: int | None = None) -> None:
        self.calls: list[ExtractedImage] = []
        self._fail_after = fail_after

    def write(self, image: ExtractedImage) -> ImageReference:
        self.calls.append(image)
        if self._fail_after is not None and len(self.calls) == self._fail_after:
            raise RuntimeError("storage failure")
        return ImageReference(preview_url=f"http://files.local/files/image-{len(self.calls)}/file-preview")


def _set_oxml_text(element: object, text: str) -> None:
    cast(_TextOxmlElement, element).text = text


def _image_part(name: str, blob: bytes = b"image-bytes") -> Part:
    return Part(PackURI(f"/word/media/{name}"), "image/png", blob)


def _generate_table_with_merged_cells() -> tuple[Table, list[list[str]]]:
    doc = Document()

    """
    The table looks like this:
    +-----+-----+-----+
    | 1-1 & 1-2 | 1-3 |
    +-----+-----+-----+
    | 2-1 | 2-2 | 2-3 |
    |  &  |-----+-----+
    | 3-1 | 3-2 | 3-3 |
    +-----+-----+-----+
    """
    table = doc.add_table(rows=3, cols=3)
    table.style = "Table Grid"

    for i in range(3):
        for j in range(3):
            cell = table.cell(i, j)
            cell.text = f"{i + 1}-{j + 1}"

    # Merge cells
    cell_0_0 = table.cell(0, 0)
    cell_0_1 = table.cell(0, 1)
    merged_cell_1 = cell_0_0.merge(cell_0_1)
    merged_cell_1.text = "1-1 & 1-2"

    cell_1_0 = table.cell(1, 0)
    cell_2_0 = table.cell(2, 0)
    merged_cell_2 = cell_1_0.merge(cell_2_0)
    merged_cell_2.text = "2-1 & 3-1"

    ground_truth = [["1-1 & 1-2", "", "1-3"], ["2-1 & 3-1", "2-2", "2-3"], ["2-1 & 3-1", "3-2", "3-3"]]

    return doc.tables[0], ground_truth


@pytest.fixture
def local_docx(tmp_path: Path) -> Path:
    """Create an empty Word document in the test's temporary directory."""
    path = tmp_path / "local.docx"
    Document().save(str(path))
    return path


class _InMemoryDocumentFetcher:
    def make_request(self, method: str, url: str, /) -> Response:
        assert (method, url) == ("GET", "https://example.com/test.docx")
        return Response(200, content=b"document")


@pytest.fixture
def downloaded_extractor() -> Generator[WordExtractor]:
    extractor = WordExtractor("https://example.com/test.docx", document_fetcher=_InMemoryDocumentFetcher())
    try:
        yield extractor
    finally:
        extractor.close()


def test_parse_row(local_docx: Path) -> None:
    table, gt = _generate_table_with_merged_cells()
    extractor = WordExtractor(str(local_docx))
    for idx, row in enumerate(table.rows):
        assert extractor._parse_row(row, {}, 3) == gt[idx]


@dataclass(frozen=True)
class _RemoteFetchCall:
    """A dispatched ``remote_fetcher.make_request`` call, parsed once at the boundary.

    The ParamSpec stub receives opaque ``P.args``/``P.kwargs``; the positional
    ``method``/``url`` are narrowed to ``str`` here so the assertions consume typed
    fields instead of re-unpacking an ad hoc ``tuple``/``dict[str, object]`` record.
    """

    method: str
    url: str
    kwargs: dict[str, object]


def test_init_downloads_via_remote_fetcher(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    doc = Document()
    doc.add_paragraph("hello")
    buf = io.BytesIO()
    doc.save(buf)
    docx_bytes = buf.getvalue()

    calls: list[_RemoteFetchCall] = []

    response = Response(200, content=docx_bytes)

    def fake_make_request[**P](*args: P.args, **kwargs: P.kwargs) -> Response:
        # Parse the opaque ParamSpec boundary once: narrow the positional method/url
        # to str so the recorded call is a typed value, not an ad hoc tuple/dict.
        method, url, *_rest = args
        if not isinstance(method, str) or not isinstance(url, str):
            raise TypeError(f"expected str method and url, got {method!r}, {url!r}")
        calls.append(_RemoteFetchCall(method=method, url=url, kwargs=kwargs))
        return response

    monkeypatch.setattr(we.remote_fetcher, "make_request", fake_make_request)

    with tempfile.NamedTemporaryFile(delete=False, dir=tmp_path) as temp_file:
        monkeypatch.setattr(we.tempfile, "NamedTemporaryFile", lambda **kwargs: temp_file)
        extractor = WordExtractor("https://example.com/test.docx")
        try:
            assert calls
            call = calls[0]
            assert call.method == "GET"
            assert call.url == "https://example.com/test.docx"
            assert "timeout" not in call.kwargs
            assert extractor.web_path == "https://example.com/test.docx"
            assert extractor.file_path != extractor.web_path
            assert temp_file.closed
            assert Path(extractor.file_path).read_bytes() == docx_bytes
            assert Document(extractor.file_path).paragraphs[0].text == "hello"
            assert response.is_closed
        finally:
            extractor.close()

        assert not Path(temp_file.name).exists()


@pytest.mark.parametrize("failure_stage", ["write", "close"])
def test_init_removes_temp_file_on_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure_stage: str) -> None:
    response = Response(200, content=b"partial document")
    monkeypatch.setattr(we.remote_fetcher, "make_request", lambda *args, **kwargs: response)
    named_temporary_file = tempfile.NamedTemporaryFile
    path = tmp_path / "unused"

    def fail_write(content: bytes) -> int:
        raise OSError("temporary file failed")

    @contextmanager
    def failing_temp_file(*, delete: bool = True) -> Generator[object]:
        nonlocal path
        with named_temporary_file(delete=delete) as temp_file:
            path = Path(temp_file.name)
            if failure_stage == "write":
                monkeypatch.setattr(temp_file, "write", fail_write)
            yield temp_file
            if failure_stage == "close":
                raise OSError("temporary file failed")

    monkeypatch.setattr(we.tempfile, "NamedTemporaryFile", failing_temp_file)

    with pytest.raises(OSError, match="temporary file failed"):
        WordExtractor("https://example.com/test.docx")

    assert response.is_closed
    assert not path.exists()


def test_init_closes_response_when_temp_creation_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    response = Response(200, content=b"document")
    monkeypatch.setattr(we.remote_fetcher, "make_request", lambda *args, **kwargs: response)

    def fail_creation(**kwargs: object) -> NoReturn:
        raise OSError("temporary file failed")

    monkeypatch.setattr(we.tempfile, "NamedTemporaryFile", fail_creation)

    with pytest.raises(OSError, match="temporary file failed"):
        WordExtractor("https://example.com/test.docx")

    assert response.is_closed


def test_extract_images_from_docx(monkeypatch: pytest.MonkeyPatch, local_docx: Path) -> None:
    external_bytes = b"ext-bytes"
    internal_bytes = b"int-bytes"
    writer = _ImageWriter()

    # Patch external image fetcher
    def fake_make_request(method: str, url: str, **kwargs: object) -> Response:
        assert method == "GET"
        assert url == "https://example.com/image.png"
        return Response(200, headers={"Content-Type": "image/png"}, content=external_bytes)

    monkeypatch.setattr(we.remote_fetcher, "make_request", fake_make_request)

    doc = Document()
    internal_part = _image_part("image1.png", internal_bytes)
    doc.part.rels.add_relationship(RT.IMAGE, "https://example.com/image.png", "rId1", is_external=True)
    doc.part.rels.add_relationship(RT.IMAGE, internal_part, "rId2")

    extractor = WordExtractor(str(local_docx), image_writer=writer)

    image_map = extractor._extract_images_from_docx(doc)

    # Returned map should contain entries for external (keyed by rId) and internal (keyed by target_part)
    assert set(image_map.keys()) == {"rId1", internal_part}
    assert all(v.startswith("![image](") and v.endswith("/file-preview)") for v in image_map.values())

    assert writer.calls == [
        ExtractedImage(content=external_bytes, extension="png", mime_type="image/png"),
        ExtractedImage(content=internal_bytes, extension="png", mime_type="image/png"),
    ]


def test_extract_images_propagates_image_writer_failure(local_docx: Path) -> None:
    doc = Document()
    doc.part.rels.add_relationship(RT.IMAGE, _image_part("image1.png", b"first"), "rId1")
    doc.part.rels.add_relationship(RT.IMAGE, _image_part("image2.png", b"second"), "rId2")

    writer = _ImageWriter(fail_after=2)
    extractor = WordExtractor(str(local_docx), image_writer=writer)

    with pytest.raises(RuntimeError, match="storage failure"):
        extractor._extract_images_from_docx(doc)

    assert writer.calls == [
        ExtractedImage(content=b"first", extension="png", mime_type="image/png"),
        ExtractedImage(content=b"second", extension="png", mime_type="image/png"),
    ]


def test_extract_hyperlinks() -> None:
    doc = Document()
    p = doc.add_paragraph("Visit ")

    # Adding a hyperlink manually
    r_id = "rId99"
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    new_run = OxmlElement("w:r")
    t = OxmlElement("w:t")
    _set_oxml_text(t, "Dify")
    new_run.append(t)
    hyperlink.append(new_run)
    p._p.append(hyperlink)

    # Add relationship to the part
    doc.part.rels.add_relationship(
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        "https://dify.ai",
        r_id,
        is_external=True,
    )

    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        doc.save(tmp.name)
        tmp_path = tmp.name

    try:
        extractor = WordExtractor(tmp_path)
        docs = extractor.extract()
        # Verify modern hyperlink extraction
        assert "Visit[Dify](https://dify.ai)" in docs[0].page_content
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_extract_legacy_hyperlinks() -> None:
    doc = Document()
    p = doc.add_paragraph()

    # Construct a legacy HYPERLINK field:
    # 1. w:fldChar (begin)
    # 2. w:instrText (HYPERLINK "http://example.com")
    # 3. w:fldChar (separate)
    # 4. w:r (visible text "Example")
    # 5. w:fldChar (end)

    run1 = OxmlElement("w:r")
    fld_char_begin = OxmlElement("w:fldChar")
    fld_char_begin.set(qn("w:fldCharType"), "begin")
    run1.append(fld_char_begin)
    p._p.append(run1)

    run2 = OxmlElement("w:r")
    instr_text = OxmlElement("w:instrText")
    _set_oxml_text(instr_text, ' HYPERLINK "http://example.com" ')
    run2.append(instr_text)
    p._p.append(run2)

    run3 = OxmlElement("w:r")
    fld_char_sep = OxmlElement("w:fldChar")
    fld_char_sep.set(qn("w:fldCharType"), "separate")
    run3.append(fld_char_sep)
    p._p.append(run3)

    run4 = OxmlElement("w:r")
    t4 = OxmlElement("w:t")
    _set_oxml_text(t4, "Example")
    run4.append(t4)
    p._p.append(run4)

    run5 = OxmlElement("w:r")
    fld_char_end = OxmlElement("w:fldChar")
    fld_char_end.set(qn("w:fldCharType"), "end")
    run5.append(fld_char_end)
    p._p.append(run5)

    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        doc.save(tmp.name)
        tmp_path = tmp.name

    try:
        extractor = WordExtractor(tmp_path)
        docs = extractor.extract()
        # Verify legacy hyperlink extraction
        assert "[Example](http://example.com)" in docs[0].page_content
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_text_only_extraction_skips_word_images(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    document = Document()
    document.add_paragraph("preview text")
    file_path = tmp_path / "preview.docx"
    document.save(str(file_path))
    extractor = WordExtractor(str(file_path))

    def fail_if_called(_document: object) -> dict[object, str]:
        pytest.fail("text-only extraction must not persist Word images")

    monkeypatch.setattr(extractor, "_extract_images_from_docx", fail_if_called)

    extracted = extractor.extract()

    assert "preview text" in extracted[0].page_content


def test_init_rejects_invalid_url_status(monkeypatch: pytest.MonkeyPatch) -> None:
    response = Response(404, content=b"")
    monkeypatch.setattr(we.remote_fetcher, "make_request", lambda method, url, **kwargs: response)

    with pytest.raises(ValueError, match="returned status code 404"):
        WordExtractor("https://example.com/missing.docx")

    assert response.is_closed


def test_init_expands_home_path_and_invalid_local_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    target_file = tmp_path / "expanded.docx"
    target_file.write_bytes(b"docx")

    monkeypatch.setattr(we.os.path, "expanduser", lambda p: str(target_file))
    monkeypatch.setattr(
        we.os.path,
        "isfile",
        lambda p: p == str(target_file),
    )

    extractor = WordExtractor("~/expanded.docx")
    assert extractor.file_path == str(target_file)

    monkeypatch.setattr(we.os.path, "isfile", lambda p: False)
    with pytest.raises(ValueError, match="is not a valid file or url"):
        WordExtractor("not-a-file")


def test_close_removes_temp_file(downloaded_extractor: WordExtractor) -> None:
    path = Path(downloaded_extractor.file_path)

    downloaded_extractor.close()

    assert not path.exists()


def test_close_is_idempotent(downloaded_extractor: WordExtractor) -> None:
    path = Path(downloaded_extractor.file_path)

    downloaded_extractor.close()
    assert not path.exists()

    with path.open("xb") as replacement:
        replacement.write(b"replacement")
    try:
        downloaded_extractor.close()
        assert path.read_bytes() == b"replacement"
    finally:
        path.unlink(missing_ok=True)


def test_close_tolerates_missing_temp_file(downloaded_extractor: WordExtractor) -> None:
    Path(downloaded_extractor.file_path).unlink()

    downloaded_extractor.close()


def test_close_preserves_local_file(tmp_path: Path) -> None:
    path = tmp_path / "local.docx"
    path.write_bytes(b"content")
    extractor = WordExtractor(str(path))

    extractor.close()

    assert path.read_bytes() == b"content"


def test_close_logs_cleanup_failure(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Cleanup failures for an owned download are logged without escaping close."""
    response = Response(200, content=b"document")
    monkeypatch.setattr(we.remote_fetcher, "make_request", lambda *args, **kwargs: response)
    extractor = WordExtractor("https://example.com/test.docx")
    path = Path(extractor.file_path)

    def fail_unlink(path: str) -> NoReturn:
        raise PermissionError("cannot remove file")

    try:
        with (
            monkeypatch.context() as cleanup_patch,
            caplog.at_level(logging.DEBUG, logger="core.rag.extractor.word_extractor"),
        ):
            cleanup_patch.setattr(we.os, "unlink", fail_unlink)
            extractor.close()

        assert "Failed to cleanup downloaded word temp file" in caplog.text
    finally:
        path.unlink(missing_ok=True)


def test_extract_images_handles_invalid_external_cases(monkeypatch: pytest.MonkeyPatch, local_docx: Path) -> None:
    doc = Document()
    doc.part.rels.add_relationship(RT.IMAGE, "image-no-url", "r1", is_external=True)
    doc.part.rels.add_relationship(RT.IMAGE, "https://example.com/image-error", "r2", is_external=True)
    doc.part.rels.add_relationship(RT.IMAGE, "https://example.com/image-unknown", "r3", is_external=True)

    def fake_make_request(method: str, url: str, **kwargs: object) -> Response:
        assert method == "GET"
        if "image-error" in url:
            raise RuntimeError("network")
        return Response(200, headers={"Content-Type": "application/unknown"}, content=b"x")

    monkeypatch.setattr(we.remote_fetcher, "make_request", fake_make_request)

    writer = _ImageWriter()
    extractor = WordExtractor(str(local_docx), image_writer=writer)

    result = extractor._extract_images_from_docx(doc)

    assert result == {}
    assert writer.calls == []


def test_extract_images_accepts_content_type_with_parameters(monkeypatch: pytest.MonkeyPatch, local_docx: Path) -> None:
    """A Content-Type parameter (e.g. ``; charset=utf-8``) must not hide the media type of the image."""

    def fake_make_request(method: str, url: str, **kwargs: object) -> Response:
        assert method == "GET"
        return Response(200, headers={"Content-Type": "image/png; charset=utf-8"}, content=b"ext-bytes")

    monkeypatch.setattr(we.remote_fetcher, "make_request", fake_make_request)

    doc = Document()
    doc.part.rels.add_relationship(RT.IMAGE, "https://example.com/logo.png", "rId1", is_external=True)

    writer = _ImageWriter()
    extractor = WordExtractor(str(local_docx), image_writer=writer)

    image_map = extractor._extract_images_from_docx(doc)

    assert set(image_map.keys()) == {"rId1"}
    assert writer.calls == [ExtractedImage(content=b"ext-bytes", extension="png", mime_type="image/png")]


def test_table_to_markdown_and_parse_helpers(monkeypatch: pytest.MonkeyPatch, local_docx: Path) -> None:
    extractor = WordExtractor(str(local_docx))

    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    parsed_rows = iter([["H1", "H2"], ["A", "B"]])
    monkeypatch.setattr(extractor, "_parse_row", lambda row, image_map, total_cols: next(parsed_rows))

    markdown = extractor._table_to_markdown(table, {})
    assert markdown == "| H1 | H2 |\n| --- | --- |\n| A | B |"

    cell = doc.add_table(rows=1, cols=1).cell(0, 0)
    image_part = _image_part("cell-image.png")
    doc.part.rels.add_relationship(RT.IMAGE, "https://example.com/ext.png", "ext", is_external=True)
    doc.part.rels.add_relationship(RT.IMAGE, image_part, "int")

    def populate_paragraph(paragraph: Paragraph) -> None:
        image_run = OxmlElement("w:r")
        for image_id in (None, "ext", "int"):
            blip = OxmlElement("a:blip")
            if image_id is not None:
                blip.set(qn("r:embed"), image_id)
            image_run.append(blip)
        paragraph._p.append(image_run)
        paragraph.add_run("plain")

    paragraph = cell.paragraphs[0]
    populate_paragraph(paragraph)
    populate_paragraph(cell.add_paragraph())

    image_map = {"ext": "EXT-IMG", image_part: "INT-IMG"}
    assert extractor._parse_cell_paragraph(paragraph, image_map) == "EXT-IMGINT-IMGplain"
    assert extractor._parse_cell(cell, image_map) == "EXT-IMGINT-IMGplain"


def test_parse_docx_reads_real_paragraph_table_order(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = Document()
    doc.add_paragraph("Before table")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Header A"
    table.cell(0, 1).text = "Header B"
    table.cell(1, 0).text = "Cell A"
    table.cell(1, 1).text = "Cell B"
    doc.add_paragraph("After table")

    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        doc.save(tmp.name)
        tmp_path = tmp.name

    extractor = WordExtractor(tmp_path)
    monkeypatch.setattr(extractor, "_extract_images_from_docx", lambda doc: {})

    try:
        assert extractor.parse_docx(tmp_path) == (
            "Before table\n| Header A | Header B |\n| --- | --- |\n| Cell A | Cell B |\nAfter table"
        )
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_parse_docx_covers_drawing_shapes_hyperlink_error_and_table_branch(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, local_docx: Path
) -> None:
    extractor = WordExtractor(str(local_docx), image_writer=_ImageWriter())

    ext_image_id = "ext-image"
    int_embed_id = "int-embed"
    shape_ext_id = "shape-ext"
    shape_int_id = "shape-int"

    internal_part = _image_part("embedded.png")
    shape_internal_part = _image_part("shape.png")
    fake_doc = Document()
    rels = fake_doc.part.rels
    rels.add_relationship(RT.IMAGE, "https://img/ext.png", ext_image_id, is_external=True)
    rels.add_relationship(RT.IMAGE, internal_part, int_embed_id)
    rels.add_relationship(RT.IMAGE, "https://img/shape.png", shape_ext_id, is_external=True)
    rels.add_relationship(RT.IMAGE, shape_internal_part, shape_int_id)
    rels.add_relationship(RT.HYPERLINK, "https://example.com", "link-ok", is_external=True)

    relationship_get = rels.get

    def get_relationship(key: str, default: _Relationship | None = None) -> _Relationship | None:
        if key == "link-bad":
            raise RuntimeError("cannot resolve relation")
        return relationship_get(key, default)

    monkeypatch.setattr(rels, "get", get_relationship)

    image_map = {
        ext_image_id: "[EXT]",
        internal_part: "[INT]",
        shape_ext_id: "[SHAPE_EXT]",
        shape_internal_part: "[SHAPE_INT]",
    }

    class FakeBlip:
        def __init__(self, embed_id: str | Part) -> None:
            self.embed_id = embed_id

        def get(self, key: str) -> str | Part:
            return self.embed_id

    class FakeDrawing:
        def __init__(self, embed_ids: list[str | Part]) -> None:
            self.embed_ids = embed_ids

        def findall(self, pattern: str) -> list[FakeBlip]:
            return [FakeBlip(embed_id) for embed_id in self.embed_ids]

    class FakeNode:
        def __init__(self, text: str | None = None, attrs: dict[str, str] | None = None) -> None:
            self.text = text
            self._attrs = attrs or {}

        def get(self, key: str) -> str | None:
            return self._attrs.get(key)

    class FakeShape:
        def __init__(self, bin_id: str | None = None, img_id: str | None = None) -> None:
            self.bin_id = bin_id
            self.img_id = img_id

        def find(self, pattern: str) -> FakeNode | None:
            if "binData" in pattern and self.bin_id:
                return FakeNode(
                    text="shape",
                    attrs={"{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id": self.bin_id},
                )
            if "imagedata" in pattern and self.img_id:
                return FakeNode(attrs={"id": self.img_id})
            return None

    class FakeFldChar:
        """Stand-in for a ``w:fldChar`` element: the extractor only reads its field type."""

        def __init__(self, fld_char_type: str | None = None) -> None:
            self._fld_char_type = fld_char_type

        def get(self, key: str) -> str | None:
            return self._fld_char_type

    @dataclass
    class FakeInstrText:
        """Stand-in for a ``w:instrText`` element: the extractor only reads its text."""

        text: str = ""

    class FakeChild:
        def __init__(
            self,
            tag: str,
            text: str = "",
            fld_chars: list[FakeFldChar] | None = None,
            instr_texts: list[FakeInstrText] | None = None,
            drawings: list[FakeDrawing] | None = None,
            shapes: list[FakeShape] | None = None,
            attrs: dict[str, str] | None = None,
            hyperlink_runs: list[FakeChild] | None = None,
        ) -> None:
            self.tag = tag
            self.text = text
            self._fld_chars: list[FakeFldChar] = fld_chars or []
            self._instr_texts: list[FakeInstrText] = instr_texts or []
            self._drawings: list[FakeDrawing] = drawings or []
            self._shapes: list[FakeShape] = shapes or []
            self._attrs = attrs or {}
            self._hyperlink_runs: list[FakeChild] = hyperlink_runs or []

        def findall(self, pattern: str) -> list[FakeChild | FakeDrawing | FakeShape | FakeFldChar | FakeInstrText]:
            if pattern == qn("w:fldChar"):
                return list(self._fld_chars)
            if pattern == qn("w:instrText"):
                return list(self._instr_texts)
            if pattern == qn("w:r"):
                return list(self._hyperlink_runs)
            if pattern.endswith("}drawing"):
                return list(self._drawings)
            if pattern.endswith("}pict"):
                return list(self._shapes)
            return []

        def get(self, key: str) -> str | None:
            return self._attrs.get(key)

    class FakeRun:
        def __init__(self, element: FakeChild, paragraph: FakeParagraph) -> None:
            self.element = element
            self.text = element.text

    @dataclass
    class FakeParagraph:
        _element: list[FakeChild]

    class FakeTable:
        rows: list[object] = []

    paragraph_main = FakeParagraph(
        [
            FakeChild(
                qn("w:r"),
                text="run-text",
                drawings=[FakeDrawing([ext_image_id, int_embed_id])],
                shapes=[FakeShape(bin_id=shape_ext_id, img_id=shape_int_id)],
            ),
            FakeChild(
                qn("w:r"),
                text="",
                drawings=[],
                shapes=[FakeShape(bin_id=shape_ext_id)],
            ),
            FakeChild(
                qn("w:hyperlink"),
                attrs={qn("r:id"): "link-ok"},
                hyperlink_runs=[FakeChild(qn("w:r"), text="LinkText")],
            ),
            FakeChild(
                qn("w:hyperlink"),
                attrs={qn("r:id"): "link-bad"},
                hyperlink_runs=[FakeChild(qn("w:r"), text="BrokenLink")],
            ),
        ]
    )
    paragraph_empty = FakeParagraph([FakeChild(qn("w:r"), text="   ")])
    table = FakeTable()

    monkeypatch.setattr(fake_doc, "iter_inner_content", lambda: iter([paragraph_main, paragraph_empty, table]))

    monkeypatch.setattr(we, "Paragraph", FakeParagraph)
    monkeypatch.setattr(we, "Table", FakeTable)
    monkeypatch.setattr(we, "DocxDocument", lambda _: fake_doc)
    monkeypatch.setattr(we, "Run", FakeRun)
    monkeypatch.setattr(extractor, "_extract_images_from_docx", lambda doc: image_map)
    monkeypatch.setattr(extractor, "_table_to_markdown", lambda table, image_map: "TABLE-MARKDOWN")

    with caplog.at_level(logging.ERROR, logger="core.rag.extractor.word_extractor"):
        content = extractor.parse_docx("dummy.docx")

    assert "[EXT]" in content
    assert "[INT]" in content
    assert "[SHAPE_EXT]" in content
    assert "[LinkText](https://example.com)" in content
    assert "BrokenLink" in content
    assert "TABLE-MARKDOWN" in content
    assert any(record.levelno == logging.ERROR for record in caplog.records)


def test_parse_cell_paragraph_hyperlink_in_table_cell_http() -> None:
    doc = Document()
    table = doc.add_table(rows=1, cols=1)
    cell = table.cell(0, 0)
    p = cell.paragraphs[0]

    # Build modern hyperlink inside table cell
    r_id = "rIdHttp1"
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    run_elem = OxmlElement("w:r")
    t = OxmlElement("w:t")
    _set_oxml_text(t, "Dify")
    run_elem.append(t)
    hyperlink.append(run_elem)
    p._p.append(hyperlink)

    # Relationship for external http link
    doc.part.rels.add_relationship(
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        "https://dify.ai",
        r_id,
        is_external=True,
    )

    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        doc.save(tmp.name)
        tmp_path = tmp.name

    try:
        reopened = Document(tmp_path)
        para = reopened.tables[0].cell(0, 0).paragraphs[0]
        extractor = WordExtractor(tmp_path)
        out = extractor._parse_cell_paragraph(para, {})
        assert out == "[Dify](https://dify.ai)"
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_parse_cell_paragraph_hyperlink_in_table_cell_mailto() -> None:
    doc = Document()
    table = doc.add_table(rows=1, cols=1)
    cell = table.cell(0, 0)
    p = cell.paragraphs[0]

    r_id = "rIdMail1"
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    run_elem = OxmlElement("w:r")
    t = OxmlElement("w:t")
    _set_oxml_text(t, "john@test.com")
    run_elem.append(t)
    hyperlink.append(run_elem)
    p._p.append(hyperlink)

    doc.part.rels.add_relationship(
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        "mailto:john@test.com",
        r_id,
        is_external=True,
    )

    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        doc.save(tmp.name)
        tmp_path = tmp.name

    try:
        reopened = Document(tmp_path)
        para = reopened.tables[0].cell(0, 0).paragraphs[0]
        extractor = WordExtractor(tmp_path)
        out = extractor._parse_cell_paragraph(para, {})
        assert out == "[john@test.com](mailto:john@test.com)"
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


_TEXT_BOX_NAMESPACES = " ".join(
    f'xmlns:{prefix}="{uri}"'
    for prefix, uri in (
        ("w", "http://schemas.openxmlformats.org/wordprocessingml/2006/main"),
        ("mc", "http://schemas.openxmlformats.org/markup-compatibility/2006"),
        ("wps", "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"),
        ("a", "http://schemas.openxmlformats.org/drawingml/2006/main"),
        ("wp", "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"),
        ("v", "urn:schemas-microsoft-com:vml"),
    )
)

_MODERN_TEXT_BOX = """
<w:p {ns}>
  <w:r><w:t>{before}</w:t></w:r>
  <w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">
    <wp:extent cx="2743200" cy="914400"/><wp:docPr id="1" name="Text Box 1"/>
    <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
      <wps:wsp><wps:txbx><w:txbxContent>
        <w:p><w:r><w:t>{inside}</w:t></w:r></w:p>
      </w:txbxContent></wps:txbx></wps:wsp>
    </a:graphicData></a:graphic>
  </wp:inline></w:drawing></w:r>
</w:p>
"""

_TEXT_BOX_WITH_VML_FALLBACK = """
<w:p {ns}>
  <w:r><w:t>{before}</w:t></w:r>
  <w:r><mc:AlternateContent>
    <mc:Choice Requires="wps"><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">
      <wp:extent cx="2743200" cy="914400"/><wp:docPr id="1" name="Text Box 1"/>
      <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
        <wps:wsp><wps:txbx><w:txbxContent>
          <w:p><w:r><w:t>{inside}</w:t></w:r></w:p>
        </w:txbxContent></wps:txbx></wps:wsp>
      </a:graphicData></a:graphic>
    </wp:inline></w:drawing></mc:Choice>
    <mc:Fallback><w:pict><v:shape id="_x0000_s1026" type="#_x0000_t202">
      <v:textbox><w:txbxContent>
        <w:p><w:r><w:t>{inside}</w:t></w:r></w:p>
      </w:txbxContent></v:textbox>
    </v:shape></w:pict></mc:Fallback>
  </mc:AlternateContent></w:r>
</w:p>
"""


def _docx_with_text_box(template: str, before: str = "Paragraph text", inside: str = "Callout") -> str:
    """Save a DOCX whose first paragraph anchors a text box, return its path."""
    from lxml import etree

    doc = Document()
    body = doc.element.body
    body.insert(
        len(body) - 1,
        etree.fromstring(template.format(ns=_TEXT_BOX_NAMESPACES, before=before, inside=inside).strip()),
    )
    doc.add_paragraph("After")

    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        doc.save(tmp.name)
        return tmp.name


def _extract_text(monkeypatch: pytest.MonkeyPatch, session: Session, path: str) -> str:
    monkeypatch.setattr(we, "storage", SimpleNamespace(save=lambda k, d: None))
    monkeypatch.setattr(we, "db", SimpleNamespace(session=session))
    apply_config_overrides(monkeypatch, FILES_URL="http://files.local", STORAGE_TYPE="local")
    try:
        return WordExtractor(path, "tenant_id", "user_id").extract()[0].page_content
    finally:
        if os.path.exists(path):
            os.remove(path)


def test_extract_reads_text_inside_a_text_box(monkeypatch: pytest.MonkeyPatch, unbound_session: Session):
    """A text box keeps its paragraphs under w:txbxContent, which Run.text never reaches."""
    content = _extract_text(monkeypatch, unbound_session, _docx_with_text_box(_MODERN_TEXT_BOX))

    assert "Callout" in content
    # In reading order, between the paragraphs it sits among.
    assert content.index("Paragraph text") < content.index("Callout") < content.index("After")


def test_extract_reads_a_text_box_with_a_vml_fallback_once(monkeypatch: pytest.MonkeyPatch, unbound_session: Session):
    """Word writes the same text under mc:Choice and again under mc:Fallback."""
    content = _extract_text(monkeypatch, unbound_session, _docx_with_text_box(_TEXT_BOX_WITH_VML_FALLBACK))

    assert content.count("Callout") == 1


def test_extract_is_unchanged_without_a_text_box(monkeypatch: pytest.MonkeyPatch, unbound_session: Session):
    doc = Document()
    doc.add_paragraph("Paragraph text")
    doc.add_paragraph("After")
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tmp:
        doc.save(tmp.name)
        path = tmp.name

    content = _extract_text(monkeypatch, unbound_session, path)

    assert content == "Paragraph text\nAfter"
