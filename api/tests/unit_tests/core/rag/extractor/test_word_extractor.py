"""Primarily used for testing merged cell scenarios"""

from __future__ import annotations

import io
import logging
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.opc.rel import _Relationship
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from httpx import Response
from PIL import Image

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


@pytest.mark.parametrize("part_name", ["image1.png", "logo.png", "Logo.PNG"])
def test_extract_preserves_image_relationships_regardless_of_part_name(tmp_path: Path, part_name: str) -> None:
    png = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(png, format="PNG")
    image_bytes = png.getvalue()
    png.seek(0)
    doc = Document()
    doc.add_paragraph("Before logo")
    doc.add_picture(png)
    doc.add_paragraph("After logo")
    image_rel = next(rel for rel in doc.part.rels.values() if rel.reltype == RT.IMAGE)
    image_rel.target_part._partname = PackURI(f"/word/media/{part_name}")
    path = tmp_path / "logo.docx"
    doc.save(str(path))
    assert len(Document(str(path)).inline_shapes) == 1

    writer = _ImageWriter()
    content = WordExtractor(str(path), image_writer=writer).extract()[0].page_content

    image_link = "![image](http://files.local/files/image-1/file-preview)"
    assert content.index("Before logo") < content.index(image_link) < content.index("After logo")
    assert writer.calls == [ExtractedImage(content=image_bytes, extension="png", mime_type="image/png")]


def test_extract_ignores_non_image_relationship_with_image_in_target(
    tmp_path: Path,
) -> None:
    doc = Document()
    doc.add_paragraph("Visible text")
    metadata = Part(PackURI("/word/image-metadata.xml"), "application/xml", b"<metadata/>")
    doc.part.rels.add_relationship(RT.CUSTOM_XML, metadata, "rIdMetadata")
    path = tmp_path / "metadata.docx"
    doc.save(str(path))

    writer = _ImageWriter()
    content = WordExtractor(str(path), image_writer=writer).extract()[0].page_content

    assert content == "Visible text"
    assert writer.calls == []


# --- Helpers and tests for malformed DOCX packages / disguised legacy .doc files (#46063) ---

_OLE2_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
_EXPECTED_BASE_CONTENT = "Hello DOCX\n| A | B |\n| --- | --- |\n| C | D |"
# LibreOffice's .docx -> .doc export flattens the table into a single paragraph,
# so a .doc built that way holds the cell texts as "ABCD" rather than a table.
_EXPECTED_LEGACY_CONTENT = "Hello DOCX\nABCD"
# Strict OOXML renames the document namespaces and the relationship Type
# URIs, but the OPC package relationships namespace stays
# http://schemas.openxmlformats.org/package/2006/relationships, so it is
# deliberately not replaced here.
_STRICT_NAMESPACE_REPLACEMENTS = [
    (
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
    ),
    (
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "http://purl.oclc.org/ooxml/officeDocument/relationships",
    ),
    (
        "http://schemas.openxmlformats.org/drawingml/2006/main",
        "http://purl.oclc.org/ooxml/drawingml/main",
    ),
    (
        "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
        "http://purl.oclc.org/ooxml/drawingml/wordprocessingDrawing",
    ),
    (
        "http://schemas.openxmlformats.org/officeDocument/2006/math",
        "http://purl.oclc.org/ooxml/officeDocument/math",
    ),
]


def _make_base_docx_bytes() -> bytes:
    doc = Document()
    doc.add_paragraph("Hello DOCX")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "A"
    table.cell(0, 1).text = "B"
    table.cell(1, 0).text = "C"
    table.cell(1, 1).text = "D"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _rewrite_docx_zip(
    data: bytes,
    replacements: list[tuple[str, str]] | None = None,
    drop: list[str] | None = None,
) -> bytes:
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as zin,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            if drop and item.filename in drop:
                continue
            content = zin.read(item.filename)
            if replacements and item.filename.endswith((".xml", ".rels")):
                text = content.decode("utf-8")
                for old, new in replacements:
                    text = text.replace(old, new)
                content = text.encode("utf-8")
            zout.writestr(item, content)
    return out.getvalue()


def _new_extractor(monkeypatch: pytest.MonkeyPatch, path: Path) -> WordExtractor:
    extractor = WordExtractor(str(path))
    monkeypatch.setattr(extractor, "_extract_images_from_docx", lambda doc: {})
    return extractor


def test_parse_docx_falls_back_to_direct_xml_for_strict_namespaces(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    strict_bytes = _rewrite_docx_zip(_make_base_docx_bytes(), _STRICT_NAMESPACE_REPLACEMENTS)
    # The fixture is a valid Strict package: document namespaces and
    # relationship Type URIs use the Strict forms, while the OPC package
    # relationships namespace is preserved.
    with zipfile.ZipFile(io.BytesIO(strict_bytes)) as package:
        assert b"http://purl.oclc.org/ooxml/wordprocessingml/main" in package.read("word/document.xml")
        root_rels = package.read("_rels/.rels")
        assert b"http://schemas.openxmlformats.org/package/2006/relationships" in root_rels
        assert b"http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument" in root_rels

    path = tmp_path / "strict.docx"
    path.write_bytes(strict_bytes)

    extractor = _new_extractor(monkeypatch, path)
    assert extractor.parse_docx(str(path)) == _EXPECTED_BASE_CONTENT


def test_parse_docx_falls_back_to_direct_xml_when_rels_stripped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stripped_bytes = _rewrite_docx_zip(_make_base_docx_bytes(), drop=["_rels/.rels"])
    # The fixture really has no root relationships part, while the document
    # part the fallback reads is still there.
    with zipfile.ZipFile(io.BytesIO(stripped_bytes)) as package:
        assert "_rels/.rels" not in package.namelist()
        assert "word/document.xml" in package.namelist()

    path = tmp_path / "stripped.docx"
    path.write_bytes(stripped_bytes)

    extractor = _new_extractor(monkeypatch, path)
    assert extractor.parse_docx(str(path)) == _EXPECTED_BASE_CONTENT


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice (soffice) is not installed")
def test_parse_docx_converts_legacy_doc_renamed_to_docx(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    base_path = tmp_path / "base.docx"
    base_path.write_bytes(_make_base_docx_bytes())
    result = subprocess.run(
        [
            "soffice",
            "--headless",
            "--convert-to",
            "doc",
            "--outdir",
            str(tmp_path),
            str(base_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    legacy_doc = tmp_path / "base.doc"
    assert legacy_doc.read_bytes()[:8] == _OLE2_MAGIC

    renamed = tmp_path / "report.docx"
    renamed.write_bytes(legacy_doc.read_bytes())

    extractor = _new_extractor(monkeypatch, renamed)
    assert extractor.parse_docx(str(renamed)) == _EXPECTED_LEGACY_CONTENT


def test_parse_docx_legacy_doc_without_libreoffice_names_the_cause(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "report.docx"
    path.write_bytes(_OLE2_MAGIC + b"\x00" * 512)
    monkeypatch.setattr(we.shutil, "which", lambda _name: None)

    extractor = _new_extractor(monkeypatch, path)
    with pytest.raises(ValueError, match=r"legacy.*\.doc.*LibreOffice"):
        extractor.parse_docx(str(path))


def test_parse_docx_non_archive_raises_clear_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "not-a-docx.docx"
    path.write_bytes(b"this is not a zip archive at all")

    extractor = _new_extractor(monkeypatch, path)
    with pytest.raises(ValueError, match="not a valid .docx package"):
        extractor.parse_docx(str(path))


def test_parse_docx_zip_without_document_xml_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
    path = tmp_path / "no-document.docx"
    path.write_bytes(buf.getvalue())

    extractor = _new_extractor(monkeypatch, path)
    with pytest.raises(ValueError, match="word/document.xml"):
        extractor.parse_docx(str(path))


def test_parse_docx_legacy_conversion_timeout_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "report.docx"
    path.write_bytes(_OLE2_MAGIC + b"\x00" * 512)
    monkeypatch.setattr(we.shutil, "which", lambda _name: "/usr/bin/soffice")

    def _times_out(cmd: list[str], **_kwargs: object) -> NoReturn:
        raise subprocess.TimeoutExpired(cmd, 120)

    monkeypatch.setattr(we.subprocess, "run", _times_out)

    extractor = _new_extractor(monkeypatch, path)
    with pytest.raises(ValueError, match="timed out"):
        extractor.parse_docx(str(path))


def test_parse_docx_legacy_conversion_uses_renamed_output(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "report.docx"
    path.write_bytes(_OLE2_MAGIC + b"\x00" * 512)
    monkeypatch.setattr(we.shutil, "which", lambda _name: "/usr/bin/soffice")

    def _convert_with_renamed_output(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        # Only a real conversion request earns the manufactured output: the
        # target must be docx and the input must be the legacy file itself.
        assert cmd[cmd.index("--convert-to") + 1] == "docx"
        assert cmd[-1] == str(path)
        outdir = Path(cmd[cmd.index("--outdir") + 1])
        (outdir / "converted.docx").write_bytes(_make_base_docx_bytes())
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(we.subprocess, "run", _convert_with_renamed_output)

    extractor = _new_extractor(monkeypatch, path)
    assert extractor.parse_docx(str(path)) == _EXPECTED_BASE_CONTENT


def test_parse_docx_legacy_conversion_failure_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "report.docx"
    path.write_bytes(_OLE2_MAGIC + b"\x00" * 512)
    monkeypatch.setattr(we.shutil, "which", lambda _name: "/usr/bin/soffice")
    monkeypatch.setattr(
        we.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 1),
    )

    extractor = _new_extractor(monkeypatch, path)
    with pytest.raises(ValueError, match="exit code 1"):
        extractor.parse_docx(str(path))


def test_parse_docx_xml_fallback_rejects_malformed_document_xml(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        zout.writestr("word/document.xml", "this is not XML at all")
    path = tmp_path / "malformed.docx"
    path.write_bytes(buf.getvalue())

    extractor = _new_extractor(monkeypatch, path)
    with pytest.raises(ValueError, match="not valid XML"):
        extractor.parse_docx(str(path))


def test_parse_docx_xml_fallback_rejects_document_xml_without_body(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        zout.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:other/></w:document>",
        )
    path = tmp_path / "no-body.docx"
    path.write_bytes(buf.getvalue())

    extractor = _new_extractor(monkeypatch, path)
    with pytest.raises(ValueError, match="has no body"):
        extractor._parse_docx_xml_fallback(str(path))


def test_is_legacy_doc_returns_false_for_unreadable_file(tmp_path: Path) -> None:
    assert WordExtractor._is_legacy_doc(str(tmp_path / "missing.docx")) is False


def test_fallback_table_to_markdown_returns_empty_string_for_table_without_rows() -> None:
    table = ET.fromstring('<w:tbl xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
    assert WordExtractor._fallback_table_to_markdown(table) == ""
