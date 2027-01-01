from collections.abc import Mapping, Sequence
from types import ModuleType
from uuid import UUID

import httpx
import pytest

from core.file import remote_file_metadata
from core.file.remote_file_metadata import FileInfo, InvalidRemoteFileMetadataError, guess_file_info_from_response


def make_response(
    url: str = "https://example.com/file.txt",
    headers: dict[str, str] | None = None,
    content: bytes | None = None,
) -> httpx.Response:
    return httpx.Response(
        200,
        request=httpx.Request("GET", url),
        headers=headers or {},
        content=content or b"",
    )


class TestGuessFileInfoFromResponse:
    def test_filename_from_url(self) -> None:
        response = make_response(
            url="https://example.com/test.pdf",
            content=b"Hello World",
        )

        info = guess_file_info_from_response(response)

        assert info == FileInfo(filename="test.pdf", extension=".pdf", mimetype="application/pdf", size=11)

    @pytest.mark.parametrize(
        ("magic_available", "expected_ext"),
        [
            (True, "txt"),
            (False, "bin"),
        ],
    )
    def test_generated_filename_when_missing(
        self,
        monkeypatch: pytest.MonkeyPatch,
        magic_available: bool,
        expected_ext: str,
    ) -> None:
        if magic_available:
            if remote_file_metadata.magic is None:
                pytest.skip("python-magic is not installed, cannot run 'magic_available=True' test variant")
        else:
            monkeypatch.setattr(remote_file_metadata, "magic", None)

        response = make_response(
            url="https://example.com/",
            content=b"Hello World",
        )

        info = guess_file_info_from_response(response)

        name, ext = info.filename.split(".")
        UUID(name)
        assert ext == expected_ext

    def test_mimetype_from_header_when_unknown(self) -> None:
        headers = {"Content-Type": "application/json"}
        response = make_response(
            url="https://example.com/file.unknown",
            headers=headers,
            content=b'{"a": 1}',
        )

        info = guess_file_info_from_response(response)

        assert info.mimetype == "application/json"

    def test_extension_added_when_missing(self) -> None:
        headers = {"Content-Type": "image/png"}
        response = make_response(
            url="https://example.com/image",
            headers=headers,
            content=b"fakepngdata",
        )

        info = guess_file_info_from_response(response)

        assert info == FileInfo(filename="image.png", extension=".png", mimetype="image/png", size=11)

    def test_content_length_used_as_size(self) -> None:
        headers = {
            "Content-Length": "1234",
            "Content-Type": "text/plain",
        }
        response = make_response(
            url="https://example.com/a.txt",
            headers=headers,
            content=b"a" * 1234,
        )

        info = guess_file_info_from_response(response)

        assert info.size == 1234

    def test_size_minus_one_when_header_missing(self) -> None:
        response = make_response(url="https://example.com/a.txt")

        info = guess_file_info_from_response(response)

        assert info == FileInfo(filename="a.txt", extension=".txt", mimetype="text/plain", size=-1)

    def test_invalid_content_length_raises_typed_metadata_error(self) -> None:
        response = make_response(headers={"Content-Length": "not-a-number"})

        with pytest.raises(InvalidRemoteFileMetadataError) as error_info:
            guess_file_info_from_response(response)

        assert isinstance(error_info.value.__cause__, ValueError)

    def test_fallback_to_bin_extension(self) -> None:
        headers = {"Content-Type": "application/octet-stream"}
        response = make_response(
            url="https://example.com/download",
            headers=headers,
            content=b"\x00\x01\x02\x03",
        )

        info = guess_file_info_from_response(response)

        assert info.extension == ".bin"
        assert info.filename.endswith(".bin")


@pytest.mark.parametrize("url", ["https://example.com/download", "https://example.com/"])
@pytest.mark.parametrize(
    ("content_type", "expected_mimetype", "expected_extension"),
    [
        ("image/png; charset=binary", "image/png", ".png"),
        ('application/pdf; name="a;b.pdf"', "application/pdf", ".pdf"),
        ("Text/Plain; charset=UTF-8", "text/plain", ".txt"),
        ("application/octet-stream; version=1", "application/octet-stream", ".bin"),
        ("image/png", "image/png", ".png"),
        (None, "application/octet-stream", ".bin"),
    ],
)
def test_header_media_type_drives_extensionless_metadata(
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    content_type: str | None,
    expected_mimetype: str,
    expected_extension: str,
) -> None:
    # Metadata must work without optional content sniffing, including HEAD responses.
    monkeypatch.setattr(remote_file_metadata, "magic", None)
    headers = {"Content-Type": content_type} if content_type is not None else {}
    response = httpx.Response(200, request=httpx.Request("HEAD", url), headers=headers)

    info = guess_file_info_from_response(response)

    assert info.mimetype == expected_mimetype
    assert info.extension == expected_extension
    assert info.filename.endswith(expected_extension)


def test_filename_mimetype_keeps_priority_over_parameterized_header() -> None:
    response = make_response(
        url="https://example.com/report.pdf",
        headers={"Content-Type": "text/plain; charset=utf-8"},
    )

    info = guess_file_info_from_response(response)

    assert (info.filename, info.extension, info.mimetype) == ("report.pdf", ".pdf", "application/pdf")


class TestMagicImportWarnings:
    @pytest.mark.parametrize(
        ("platform_name", "expected_message"),
        [
            ("Windows", "pip install python-magic-bin"),
            ("Darwin", "brew install libmagic"),
            ("Linux", "sudo apt-get install libmagic1"),
            ("Other", "install `libmagic`"),
        ],
    )
    def test_magic_import_warning_per_platform(
        self,
        monkeypatch: pytest.MonkeyPatch,
        platform_name: str,
        expected_message: str,
    ) -> None:
        import builtins
        import importlib

        # Force ImportError when "magic" is imported
        real_import = builtins.__import__

        def fake_import(
            name: str,
            global_vars: Mapping[str, object] | None = None,
            local_vars: Mapping[str, object] | None = None,
            fromlist: Sequence[str] = (),
            level: int = 0,
        ) -> ModuleType:
            if name == "magic":
                raise ImportError("No module named magic")
            return real_import(name, global_vars, local_vars, fromlist, level)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        monkeypatch.setattr("platform.system", lambda: platform_name)

        # Remove the metadata module so it imports fresh
        import sys

        original_metadata = sys.modules.get(remote_file_metadata.__name__)
        sys.modules.pop(remote_file_metadata.__name__, None)

        try:
            with pytest.warns(UserWarning, match="To use python-magic") as warning:
                importlib.import_module(remote_file_metadata.__name__)
            assert expected_message in str(warning[0].message)
        finally:
            if original_metadata is not None:
                sys.modules[remote_file_metadata.__name__] = original_metadata


@pytest.mark.parametrize(
    ("headers", "content", "expected"),
    [
        pytest.param(
            {"Content-Disposition": "attachment; filename=myfile.csv", "Content-Type": "text/csv"},
            b"Hello World",
            FileInfo(filename="myfile.csv", extension=".csv", mimetype="text/csv", size=11),
            id="unquoted-with-content-type",
        ),
        pytest.param(
            {"Content-Disposition": "attachment; filename=myfile.csv"},
            b"",
            FileInfo(filename="myfile.csv", extension=".csv", mimetype="text/csv", size=-1),
            id="unquoted",
        ),
        pytest.param(
            {"Content-Disposition": 'attachment; filename="report.pdf"'},
            b"",
            FileInfo(filename="report.pdf", extension=".pdf", mimetype="application/pdf", size=-1),
            id="quoted-strips-quotes",
        ),
        pytest.param(
            {"Content-Disposition": 'attachment; filename="a;b.csv"'},
            b"",
            FileInfo(filename="a;b.csv", extension=".csv", mimetype="text/csv", size=-1),
            id="quoted-keeps-semicolon",
        ),
    ],
)
def test_filename_from_content_disposition(headers: dict[str, str], content: bytes, expected: FileInfo) -> None:
    response = make_response(url="https://example.com/", headers=headers, content=content)

    assert guess_file_info_from_response(response) == expected


@pytest.mark.parametrize(
    ("content_disposition", "expected"),
    [
        ('attachment; filename="quarterly-report.pdf"', ("quarterly-report.pdf", ".pdf", "application/pdf")),
        ("attachment; filename=myfile.csv", ("myfile.csv", ".csv", "text/csv")),
    ],
)
def test_content_disposition_filename_takes_precedence_over_url_basename(
    content_disposition: str, expected: tuple[str, str, str]
) -> None:
    response = make_response(
        url="https://example.com/download?id=123",
        headers={"Content-Disposition": content_disposition, "Content-Type": "application/octet-stream"},
    )

    info = guess_file_info_from_response(response)

    assert (info.filename, info.extension, info.mimetype) == expected


def test_empty_content_disposition_filename_falls_back_to_url_basename() -> None:
    response = make_response(
        url="https://example.com/report.txt",
        headers={"Content-Disposition": 'attachment; filename=""', "Content-Type": "text/plain"},
    )

    info = guess_file_info_from_response(response)

    assert (info.filename, info.extension, info.mimetype) == ("report.txt", ".txt", "text/plain")
