"""Primarily used for testing merged cell scenarios"""

from __future__ import annotations

import io
import logging
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

import pytest
from docx import Document
from docx.document import Document as DocxDocument
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.opc.rel import _Relationship
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from httpx import Response

import core.rag.extractor.word_extractor as we
from core.rag.extractor.word_extractor import WordExtractor
from services.extraction.contracts import ExtractedImage, ImageReference


class _ImageWriter:
    def __init__(self, *, fail_after: int | None = None) -> None:
        self.calls: list[ExtractedImage] = []
        self._fail_after = fail_after

    def write(self, image: ExtractedImage) -> ImageReference:
        self.calls.append(image)
        if self._fail_after is not None and len(self.calls) == self._fail_after:
            raise RuntimeError("storage failure")
        return ImageReference(preview_url=f"http://files.local/files/image-{len(self.calls)}/file-preview")


def _append_xml(paragraph: Paragraph, children: str) -> None:
    """Append raw WordprocessingML run or hyperlink elements to a real paragraph."""
    namespaces = nsdecls("w", "a", "r") + ' xmlns:v="urn:schemas-microsoft-com:vml"'
    wrapper = parse_xml(f"<w:p {namespaces}>{children}</w:p>")
    for child in list(wrapper):
        paragraph._p.append(child)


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


def test_extract_hyperlinks(tmp_path: Path) -> None:
    doc = Document()
    _append_xml(doc.add_paragraph("Visit "), '<w:hyperlink r:id="rId99"><w:r><w:t>Dify</w:t></w:r></w:hyperlink>')
    doc.part.rels.add_relationship(RT.HYPERLINK, "https://dify.ai", "rId99", is_external=True)
    path = tmp_path / "links.docx"
    doc.save(str(path))

    docs = WordExtractor(str(path)).extract()

    assert [document.page_content for document in docs] == ["Visit[Dify](https://dify.ai)"]


def test_extract_legacy_hyperlinks(tmp_path: Path) -> None:
    doc = Document()
    _append_xml(
        doc.add_paragraph(),
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText> HYPERLINK "http://example.com" </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Example</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>',
    )
    path = tmp_path / "legacy.docx"
    doc.save(str(path))

    docs = WordExtractor(str(path)).extract()

    assert [document.page_content for document in docs] == ["[Example](http://example.com)"]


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


def test_parse_docx_reads_real_paragraph_table_order(tmp_path: Path) -> None:
    doc = Document()
    doc.add_paragraph("Before table")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Header A"
    table.cell(0, 1).text = "Header B"
    table.cell(1, 0).text = "Cell A"
    table.cell(1, 1).text = "Cell B"
    doc.add_paragraph("After table")
    path = tmp_path / "table.docx"
    doc.save(str(path))

    assert WordExtractor(str(path)).parse_docx(str(path)) == (
        "Before table\n| Header A | Header B |\n| --- | --- |\n| Cell A | Cell B |\nAfter table"
    )


def test_parse_docx_covers_drawing_shapes_hyperlink_error_and_table_branch(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, local_docx: Path
) -> None:
    """Drawings win over VML shapes in one run, and an unresolvable link keeps its text."""
    doc = Document()
    rels = doc.part.rels
    rels.add_relationship(RT.IMAGE, "https://img/ext.png", "ext-image", is_external=True)
    rels.add_relationship(RT.IMAGE, _image_part("embedded.png", b"embedded"), "int-embed")
    rels.add_relationship(RT.IMAGE, "https://img/shape.png", "shape-ext", is_external=True)
    rels.add_relationship(RT.IMAGE, _image_part("shape.png", b"shape"), "shape-int")
    rels.add_relationship(RT.HYPERLINK, "https://example.com", "link-ok", is_external=True)
    _append_xml(
        doc.add_paragraph(),
        '<w:r><w:drawing><a:blip r:embed="ext-image"/><a:blip r:embed="int-embed"/></w:drawing>'
        '<w:pict><w:binData r:id="shape-ext">shape</w:binData><v:imagedata id="shape-int"/></w:pict>'
        "<w:t>run-text</w:t></w:r>"
        '<w:r><w:pict><w:binData r:id="shape-ext">shape</w:binData></w:pict></w:r>'
        '<w:r><w:pict><v:imagedata id="shape-int"/></w:pict></w:r>'
        '<w:hyperlink r:id="link-ok"><w:r><w:t>LinkText</w:t></w:r></w:hyperlink>'
        '<w:hyperlink r:id="link-bad"><w:r><w:t>BrokenLink</w:t></w:r></w:hyperlink>',
    )
    doc.add_paragraph("   ")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "Cell"

    relationship_get = rels.get

    def get_relationship(key: str, default: _Relationship | None = None) -> _Relationship | None:
        if key == "link-bad":
            raise RuntimeError("cannot resolve relation")
        return relationship_get(key, default)

    def fake_make_request(method: str, url: str) -> Response:
        return Response(200, headers={"Content-Type": "image/png"}, content=url.encode())

    monkeypatch.setattr(rels, "get", get_relationship)
    monkeypatch.setattr(we, "DocxDocument", lambda _: doc)
    monkeypatch.setattr(we.remote_fetcher, "make_request", fake_make_request)
    writer = _ImageWriter()

    with caplog.at_level(logging.ERROR, logger="core.rag.extractor.word_extractor"):
        content = WordExtractor(str(local_docx), image_writer=writer).parse_docx("dummy.docx")

    # The writer numbers images in relationship order, so each URL identifies one relationship.
    assert [image.content for image in writer.calls] == [
        b"https://img/ext.png",
        b"embedded",
        b"https://img/shape.png",
        b"shape",
    ]
    external, embedded, shape_external, shape_internal = (
        f"![image](http://files.local/files/image-{number}/file-preview)" for number in range(1, 5)
    )
    assert content == (
        f"{external}{embedded}run-text{shape_external}{shape_internal}"
        "[LinkText](https://example.com)BrokenLink"
        "\n\n\n| Cell |\n| --- |"
    )
    assert [(record.levelno, record.getMessage()) for record in caplog.records] == [
        (logging.ERROR, "Failed to resolve URL for hyperlink with r:id: link-bad")
    ]


@pytest.mark.parametrize(
    ("text", "target"),
    [("Dify", "https://dify.ai"), ("john@test.com", "mailto:john@test.com")],
    ids=["http", "mailto"],
)
def test_parse_cell_paragraph_hyperlink_in_table_cell(tmp_path: Path, text: str, target: str) -> None:
    doc = Document()
    paragraph = doc.add_table(rows=1, cols=1).cell(0, 0).paragraphs[0]
    _append_xml(paragraph, f'<w:hyperlink r:id="rIdLink"><w:r><w:t>{text}</w:t></w:r></w:hyperlink>')
    doc.part.rels.add_relationship(RT.HYPERLINK, target, "rIdLink", is_external=True)
    path = tmp_path / "cell-link.docx"
    doc.save(str(path))

    reopened = Document(str(path)).tables[0].cell(0, 0).paragraphs[0]

    assert WordExtractor(str(path))._parse_cell_paragraph(reopened, {}) == f"[{text}]({target})"


def _tiny_png_bytes() -> bytes:
    """Return a minimal valid 1x1 RGB PNG that python-docx can embed."""
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
    )


def _nested_table_docx() -> DocxDocument:
    """Outer 1x1 table whose cell contains text and a nested table with an image."""
    from docx.shared import Inches

    doc = Document()
    outer = doc.add_table(rows=1, cols=1)
    outer_cell = outer.cell(0, 0)
    outer_cell.text = "before-nested"
    nested = outer_cell.add_table(rows=1, cols=2)
    nested.cell(0, 0).text = "nested-left"
    image_cell = nested.cell(0, 1)
    image_cell.text = "nested-right"
    image_cell.paragraphs[0].add_run().add_picture(io.BytesIO(_tiny_png_bytes()), width=Inches(0.2))
    return doc


def _image_map_for(doc: DocxDocument) -> dict[object, str]:
    # Production keys internal images by relationship target part.
    return {
        rel.target_part: "![image](http://files.local/files/x/file-preview)"
        for rel in doc.part.rels.values()
        if "image" in rel.reltype and not rel.is_external
    }


def test_parse_cell_includes_text_and_images_from_nested_tables(tmp_path: Path) -> None:
    doc = _nested_table_docx()
    path = tmp_path / "nested.docx"
    doc.save(str(path))
    image_map = _image_map_for(doc)
    assert image_map, "test setup must embed at least one image relationship"

    extractor = WordExtractor(str(path))
    parsed = extractor._parse_cell(doc.tables[0].cell(0, 0), image_map)

    assert "before-nested" in parsed
    assert "nested-left" in parsed
    assert "nested-right" in parsed
    assert "![image](http://files.local/files/x/file-preview)" in parsed


def test_extract_references_images_inside_nested_tables(tmp_path: Path) -> None:
    docx_path = tmp_path / "nested.docx"
    _nested_table_docx().save(str(docx_path))
    writer = _ImageWriter()

    docs = WordExtractor(str(docx_path), image_writer=writer).extract()

    content = "\n".join(doc.page_content for doc in docs)
    assert writer.calls, "nested image should be saved through the image writer"
    assert "nested-left" in content
    assert "![image]" in content
