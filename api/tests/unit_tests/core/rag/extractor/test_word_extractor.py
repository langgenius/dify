"""Primarily used for testing merged cell scenarios"""

from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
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
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import core.rag.extractor.word_extractor as we
from core.rag.extractor.word_extractor import WordExtractor
from extensions.storage.opendal_storage import OpenDALStorage
from models.model import UploadFile
from tests.helpers.unit.config_override import apply_config_overrides


class _TextOxmlElement(Protocol):
    text: str | None


# Unbound, so any query or flush through it fails: for extractors that must not touch the database.
_NO_DATABASE: sessionmaker[Session] = sessionmaker()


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


def test_parse_row() -> None:
    table, gt = _generate_table_with_merged_cells()
    extractor = object.__new__(WordExtractor)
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
        extractor = WordExtractor("https://example.com/test.docx", "tenant_id", "user_id", session_maker=_NO_DATABASE)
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
        WordExtractor("https://example.com/test.docx", "tenant", "user", session_maker=_NO_DATABASE)

    assert response.is_closed
    assert not path.exists()


def test_init_closes_response_when_temp_creation_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    response = Response(200, content=b"document")
    monkeypatch.setattr(we.remote_fetcher, "make_request", lambda *args, **kwargs: response)

    def fail_creation(**kwargs: object) -> NoReturn:
        raise OSError("temporary file failed")

    monkeypatch.setattr(we.tempfile, "NamedTemporaryFile", fail_creation)

    with pytest.raises(OSError, match="temporary file failed"):
        WordExtractor("https://example.com/test.docx", "tenant", "user", session_maker=_NO_DATABASE)

    assert response.is_closed


@pytest.mark.parametrize("inject_session", [False, True])
def test_extract_images_from_docx(
    monkeypatch: pytest.MonkeyPatch,
    inject_session: bool,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    external_bytes = b"ext-bytes"
    internal_bytes = b"int-bytes"

    # Patch storage.save to capture writes
    saves: list[tuple[str, bytes]] = []

    def save(key: str, data: bytes) -> None:
        saves.append((key, data))

    monkeypatch.setattr(we.storage, "save", save)

    # Patch config values used for URL composition and storage type
    apply_config_overrides(monkeypatch, FILES_URL="http://files.local", STORAGE_TYPE="local")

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

    extractor = object.__new__(WordExtractor)
    extractor.tenant_id = "00000000-0000-0000-0000-000000000001"
    extractor.user_id = "00000000-0000-0000-0000-000000000002"
    extractor._session = sqlite_session if inject_session else None
    extractor._session_maker = sqlite_session_factory

    image_map = extractor._extract_images_from_docx(doc)

    # Returned map should contain entries for external (keyed by rId) and internal (keyed by target_part)
    assert set(image_map.keys()) == {"rId1", internal_part}
    assert all(v.startswith("![image](") and v.endswith("/file-preview)") for v in image_map.values())

    # Storage should receive both payloads
    payloads = {data for _, data in saves}
    assert external_bytes in payloads
    assert internal_bytes in payloads

    assert len(sqlite_session.scalars(select(UploadFile)).all()) == 2
    # The caller commits an injected session; otherwise a short-lived session already committed the rows.
    sqlite_session.rollback()
    assert len(sqlite_session.scalars(select(UploadFile)).all()) == (0 if inject_session else 2)


def test_extract_images_does_not_stage_partial_files_on_storage_failure(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    doc = Document()
    doc.part.rels.add_relationship(RT.IMAGE, _image_part("image1.png", b"first"), "rId1")
    doc.part.rels.add_relationship(RT.IMAGE, _image_part("image2.png", b"second"), "rId2")

    save_calls = 0

    def save(key: str, data: bytes) -> None:
        nonlocal save_calls
        save_calls += 1
        if save_calls == 2:
            raise RuntimeError("storage failure")

    monkeypatch.setattr(we.storage, "save", save)
    apply_config_overrides(monkeypatch, FILES_URL="http://files.local", STORAGE_TYPE="local")

    extractor = object.__new__(WordExtractor)
    extractor.tenant_id = "00000000-0000-0000-0000-000000000001"
    extractor.user_id = "00000000-0000-0000-0000-000000000002"
    extractor._session = sqlite_session

    with pytest.raises(RuntimeError, match="storage failure"):
        extractor._extract_images_from_docx(doc)

    assert sqlite_session.scalars(select(UploadFile)).all() == []


def test_extract_images_from_docx_uses_internal_files_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that INTERNAL_FILES_URL takes precedence over FILES_URL for plugin access."""
    # Test the URL generation logic directly
    from configs import dify_config

    apply_config_overrides(
        monkeypatch,
        FILES_URL="http://external.example.com",
        INTERNAL_FILES_URL="http://internal.docker:5001",
    )

    upload_file_id = "test_file_id"

    base_url = dify_config.INTERNAL_FILES_URL or dify_config.FILES_URL
    generated_url = f"{base_url}/files/{upload_file_id}/file-preview"

    assert "http://internal.docker:5001" in generated_url, f"Expected internal URL, got: {generated_url}"
    assert "http://external.example.com" not in generated_url, f"Should not use external URL, got: {generated_url}"


def test_extract_hyperlinks(monkeypatch: pytest.MonkeyPatch, unbound_session: Session) -> None:
    # Patch db and storage to avoid issues during image extraction (even if no images are present)
    apply_config_overrides(monkeypatch, FILES_URL="http://files.local", STORAGE_TYPE="local")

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
        extractor = WordExtractor(tmp_path, "tenant_id", "user_id", session=unbound_session, session_maker=_NO_DATABASE)
        docs = extractor.extract()
        # Verify modern hyperlink extraction
        assert "Visit[Dify](https://dify.ai)" in docs[0].page_content
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_extract_legacy_hyperlinks(monkeypatch: pytest.MonkeyPatch, unbound_session: Session) -> None:
    # Mock db and storage
    apply_config_overrides(monkeypatch, FILES_URL="http://files.local", STORAGE_TYPE="local")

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
        extractor = WordExtractor(tmp_path, "tenant_id", "user_id", session=unbound_session, session_maker=_NO_DATABASE)
        docs = extractor.extract()
        # Verify legacy hyperlink extraction
        assert "[Example](http://example.com)" in docs[0].page_content
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_init_rejects_invalid_url_status(monkeypatch: pytest.MonkeyPatch) -> None:
    response = Response(404, content=b"")
    monkeypatch.setattr(we.remote_fetcher, "make_request", lambda method, url, **kwargs: response)

    with pytest.raises(ValueError, match="returned status code 404"):
        WordExtractor("https://example.com/missing.docx", "tenant", "user", session_maker=_NO_DATABASE)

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

    extractor = WordExtractor("~/expanded.docx", "tenant", "user", session_maker=_NO_DATABASE)
    assert extractor.file_path == str(target_file)

    monkeypatch.setattr(we.os.path, "isfile", lambda p: False)
    with pytest.raises(ValueError, match="is not a valid file or url"):
        WordExtractor("not-a-file", "tenant", "user", session_maker=_NO_DATABASE)


def test_close_removes_temp_file(tmp_path: Path) -> None:
    extractor = object.__new__(WordExtractor)
    extractor._closed = False
    path = tmp_path / "downloaded.docx"
    path.write_bytes(b"content")
    extractor.temp_file_path = str(path)

    extractor.close()

    assert not path.exists()


def test_close_is_idempotent(tmp_path: Path) -> None:
    extractor = object.__new__(WordExtractor)
    extractor._closed = False
    path = tmp_path / "downloaded.docx"
    path.write_bytes(b"content")
    extractor.temp_file_path = str(path)

    extractor.close()
    assert not path.exists()

    path.write_bytes(b"replacement")
    extractor.close()

    assert path.read_bytes() == b"replacement"


def test_close_tolerates_missing_temp_file(tmp_path: Path) -> None:
    extractor = object.__new__(WordExtractor)
    extractor._closed = False
    extractor.temp_file_path = str(tmp_path / "missing.docx")

    extractor.close()


def test_close_preserves_local_file(tmp_path: Path) -> None:
    path = tmp_path / "local.docx"
    path.write_bytes(b"content")
    extractor = WordExtractor(str(path), "tenant", "user", session_maker=_NO_DATABASE)

    extractor.close()

    assert path.read_bytes() == b"content"


def test_close_logs_cleanup_failure(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Cleanup failures for an owned download are logged without escaping close."""
    response = Response(200, content=b"document")
    monkeypatch.setattr(we.remote_fetcher, "make_request", lambda *args, **kwargs: response)
    extractor = WordExtractor("https://example.com/test.docx", "tenant", "user", session_maker=_NO_DATABASE)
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


def test_extract_images_handles_invalid_external_cases(monkeypatch: pytest.MonkeyPatch) -> None:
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
    apply_config_overrides(monkeypatch, FILES_URL="http://files.local")

    extractor = object.__new__(WordExtractor)
    extractor.tenant_id = "tenant"
    extractor.user_id = "user"
    extractor._session = None
    # An unbound factory fails on any query or flush, so this also checks that nothing touches the database.
    extractor._session_maker = _NO_DATABASE

    result = extractor._extract_images_from_docx(doc)

    assert result == {}


def test_extract_images_accepts_content_type_with_parameters(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    """A Content-Type parameter (e.g. ``; charset=utf-8``) must not hide the media type of the image."""
    saves: list[tuple[str, bytes]] = []

    def save(key: str, data: bytes) -> None:
        saves.append((key, data))

    monkeypatch.setattr(we.storage, "save", save)
    apply_config_overrides(monkeypatch, FILES_URL="http://files.local", STORAGE_TYPE="local")

    def fake_make_request(method: str, url: str, **kwargs: object) -> Response:
        assert method == "GET"
        return Response(200, headers={"Content-Type": "image/png; charset=utf-8"}, content=b"ext-bytes")

    monkeypatch.setattr(we.remote_fetcher, "make_request", fake_make_request)

    doc = Document()
    doc.part.rels.add_relationship(RT.IMAGE, "https://example.com/logo.png", "rId1", is_external=True)

    extractor = WordExtractor(
        file_path=__file__,
        tenant_id="00000000-0000-0000-0000-000000000001",
        user_id="00000000-0000-0000-0000-000000000002",
        session=sqlite_session,
        session_maker=_NO_DATABASE,
    )

    image_map = extractor._extract_images_from_docx(doc)

    assert set(image_map.keys()) == {"rId1"}
    assert len(saves) == 1
    assert saves[0][0].endswith(".png")
    assert saves[0][1] == b"ext-bytes"


def test_table_to_markdown_and_parse_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor = object.__new__(WordExtractor)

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

    extractor = object.__new__(WordExtractor)
    monkeypatch.setattr(extractor, "_extract_images_from_docx", lambda doc: {})

    try:
        assert extractor.parse_docx(tmp_path) == (
            "Before table\n| Header A | Header B |\n| --- | --- |\n| Cell A | Cell B |\nAfter table"
        )
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def test_parse_docx_covers_drawing_shapes_hyperlink_error_and_table_branch(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    extractor = object.__new__(WordExtractor)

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
        extractor = object.__new__(WordExtractor)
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
        extractor = object.__new__(WordExtractor)
        out = extractor._parse_cell_paragraph(para, {})
        assert out == "[john@test.com](mailto:john@test.com)"
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@pytest.fixture
def local_image_storage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> OpenDALStorage:
    local_storage = OpenDALStorage(scheme="fs", root=str(tmp_path / "storage"))
    monkeypatch.setattr(we.storage, "storage_runner", local_storage, raising=False)
    apply_config_overrides(monkeypatch, FILES_URL="http://files.local", STORAGE_TYPE="local")
    return local_storage


@pytest.mark.parametrize("part_name", ["image1.png", "logo.png", "Logo.PNG"])
def test_extract_preserves_image_relationships_regardless_of_part_name(
    tmp_path: Path, sqlite_session: Session, local_image_storage: OpenDALStorage, part_name: str
) -> None:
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

    content = (
        WordExtractor(
            str(path),
            "00000000-0000-0000-0000-000000000001",
            "00000000-0000-0000-0000-000000000002",
            session=sqlite_session,
            session_maker=_NO_DATABASE,
        )
        .extract()[0]
        .page_content
    )

    upload = sqlite_session.scalars(select(UploadFile)).one()
    image_link = f"![image](http://files.local/files/{upload.id}/file-preview)"
    assert content.index("Before logo") < content.index(image_link) < content.index("After logo")
    assert local_image_storage.load_once(upload.key) == image_bytes


def test_extract_ignores_non_image_relationship_with_image_in_target(
    tmp_path: Path, sqlite_session: Session, local_image_storage: OpenDALStorage
) -> None:
    doc = Document()
    doc.add_paragraph("Visible text")
    metadata = Part(PackURI("/word/image-metadata.xml"), "application/xml", b"<metadata/>")
    doc.part.rels.add_relationship(RT.CUSTOM_XML, metadata, "rIdMetadata")
    path = tmp_path / "metadata.docx"
    doc.save(str(path))

    content = (
        WordExtractor(str(path), "tenant", "user", session=sqlite_session, session_maker=_NO_DATABASE)
        .extract()[0]
        .page_content
    )

    assert content == "Visible text"
    assert sqlite_session.scalars(select(UploadFile)).all() == []
    assert not local_image_storage.exists("image_files/")


# --- Helpers and tests for malformed DOCX packages / disguised legacy .doc files (#46063) ---

_OLE2_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
_EXPECTED_BASE_CONTENT = "Hello DOCX\n| A | B |\n| --- | --- |\n| C | D |"
# LibreOffice's .docx -> .doc export flattens the table into a single paragraph,
# so a .doc built that way holds the cell texts as "ABCD" rather than a table.
_EXPECTED_LEGACY_CONTENT = "Hello DOCX\nABCD"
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
        "http://schemas.openxmlformats.org/package/2006/relationships",
        "http://purl.oclc.org/ooxml/officeDocument/relationships",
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
    with zipfile.ZipFile(io.BytesIO(data)) as zin:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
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
    extractor = WordExtractor(str(path), "tenant_id", "user_id", session_maker=_NO_DATABASE)
    monkeypatch.setattr(extractor, "_extract_images_from_docx", lambda doc: {})
    return extractor


def test_parse_docx_falls_back_to_direct_xml_for_strict_namespaces(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    strict_bytes = _rewrite_docx_zip(_make_base_docx_bytes(), _STRICT_NAMESPACE_REPLACEMENTS)
    # Sanity: python-docx itself cannot open the Strict package.
    with pytest.raises(AttributeError, match="Relationship_lst"):
        Document(io.BytesIO(strict_bytes))

    path = tmp_path / "strict.docx"
    path.write_bytes(strict_bytes)

    extractor = _new_extractor(monkeypatch, path)
    assert extractor.parse_docx(str(path)) == _EXPECTED_BASE_CONTENT


def test_parse_docx_falls_back_to_direct_xml_when_rels_stripped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stripped_bytes = _rewrite_docx_zip(_make_base_docx_bytes(), drop=["_rels/.rels"])
    # Sanity: python-docx itself cannot open the package without root rels.
    with pytest.raises(KeyError, match="officeDocument"):
        Document(io.BytesIO(stripped_bytes))

    path = tmp_path / "stripped.docx"
    path.write_bytes(stripped_bytes)

    extractor = _new_extractor(monkeypatch, path)
    assert extractor.parse_docx(str(path)) == _EXPECTED_BASE_CONTENT


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice (soffice) is not installed")
def test_parse_docx_converts_legacy_doc_renamed_to_docx(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    base_path = tmp_path / "base.docx"
    base_path.write_bytes(_make_base_docx_bytes())
    result = subprocess.run(
        ["soffice", "--headless", "--convert-to", "doc", "--outdir", str(tmp_path), str(base_path)],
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
        outdir = Path(cmd[5])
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
