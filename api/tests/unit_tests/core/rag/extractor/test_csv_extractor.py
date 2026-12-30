import csv
import io
from pathlib import Path
from types import SimpleNamespace, TracebackType
from typing import Self, override

import pandas as pd
import pytest

import core.rag.extractor.csv_extractor as csv_module
from core.rag.extractor.csv_extractor import CSVExtractor


class _ManagedStringIO(io.StringIO):
    @override
    def __enter__(self) -> Self:
        return self

    @override
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()


class TestCSVExtractor:
    @pytest.mark.parametrize("value", ["00123", "1.00", "1e3", "NA", "NULL", "N/A", "", "hello"])
    def test_extract_preserves_cell_text(self, tmp_path: Path, value: str) -> None:
        file_path = tmp_path / "data.csv"
        file_path.write_text(f"value,body\n{value},reference\n", encoding="utf-8")

        docs = CSVExtractor(str(file_path), encoding="utf-8", source_column="value").extract()

        assert len(docs) == 1
        assert docs[0].page_content == f"value: {value};body: reference"
        assert docs[0].metadata["source"] == value

    def test_extract_header_none_uses_integer_column_labels(self, tmp_path: Path) -> None:
        file_path = tmp_path / "headerless.csv"
        file_path.write_text("00123,NA\n00456,NULL\n", encoding="utf-8")

        docs = CSVExtractor(str(file_path), encoding="utf-8", csv_args={"header": None}).extract()

        assert len(docs) == 2
        assert docs[0].page_content == "0: 00123;1: NA"
        assert docs[1].page_content == "0: 00456;1: NULL"

    def test_extract_explicit_integer_names_in_csv_args(self, tmp_path: Path) -> None:
        file_path = tmp_path / "named.csv"
        file_path.write_text("a,b\n", encoding="utf-8")

        docs = CSVExtractor(str(file_path), encoding="utf-8", csv_args={"header": None, "names": [10, 20]}).extract()

        assert len(docs) == 1
        assert docs[0].page_content == "10: a;20: b"

    def test_extract_honors_explicit_csv_args(self, tmp_path: Path) -> None:
        file_path = tmp_path / "data.csv"
        file_path.write_text("value;body\n00123;NA\n", encoding="utf-8")
        csv_args = {"sep": ";", "dtype": {"value": int}, "keep_default_na": True}

        docs = CSVExtractor(str(file_path), encoding="utf-8", csv_args=csv_args).extract()

        assert docs[0].page_content == "value: 123.0;body: nan"
        assert csv_args == {"sep": ";", "dtype": {"value": int}, "keep_default_na": True}

    @pytest.mark.parametrize("policy", ["skip", "warn", "error"])
    def test_extract_honors_on_bad_lines_policy(self, tmp_path: Path, policy: str) -> None:
        file_path = tmp_path / "data.csv"
        file_path.write_text("id,body\n00123,NA\nbad,extra,field\n00456,NULL\n", encoding="utf-8")
        csv_args = {"on_bad_lines": policy}
        extractor = CSVExtractor(str(file_path), encoding="utf-8", source_column="id", csv_args=csv_args)

        if policy == "error":
            with pytest.raises(pd.errors.ParserError):
                extractor.extract()
        elif policy == "warn":
            with pytest.warns(pd.errors.ParserWarning):
                docs = extractor.extract()
            assert [doc.page_content for doc in docs] == ["id: 00123;body: NA", "id: 00456;body: NULL"]
            assert [doc.metadata["source"] for doc in docs] == ["00123", "00456"]
        else:
            docs = extractor.extract()
            assert [doc.page_content for doc in docs] == ["id: 00123;body: NA", "id: 00456;body: NULL"]
            assert [doc.metadata["source"] for doc in docs] == ["00123", "00456"]

        assert csv_args == {"on_bad_lines": policy}

    def test_extract_defaults_to_skipping_bad_lines(self, tmp_path: Path) -> None:
        file_path = tmp_path / "data.csv"
        file_path.write_text("id,body\n00123,NA\nbad,extra,field\n00456,NULL\n", encoding="utf-8")

        docs = CSVExtractor(str(file_path), encoding="utf-8", source_column="id").extract()

        assert [doc.page_content for doc in docs] == ["id: 00123;body: NA", "id: 00456;body: NULL"]
        assert [doc.metadata["source"] for doc in docs] == ["00123", "00456"]

    def test_extract_success_with_source_column(self, tmp_path: Path) -> None:
        file_path = tmp_path / "data.csv"
        file_path.write_text("id,body\nsource-1,hello\n", encoding="utf-8")

        extractor = CSVExtractor(str(file_path), source_column="id")
        docs = extractor.extract()

        assert len(docs) == 1
        assert docs[0].page_content == "id: source-1;body: hello"
        assert docs[0].metadata == {"source": "source-1", "row": 0}

    def test_extract_raises_when_source_column_missing(self, tmp_path: Path) -> None:
        file_path = tmp_path / "data.csv"
        file_path.write_text("id,body\nsource-1,hello\n", encoding="utf-8")

        extractor = CSVExtractor(str(file_path), source_column="missing_col")

        with pytest.raises(ValueError, match="Source column 'missing_col' not found"):
            extractor.extract()

    def test_extract_wraps_unicode_error_when_autodetect_disabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = CSVExtractor("dummy.csv", autodetect_encoding=False)

        def raise_decode[**P](*args: P.args, **kwargs: P.kwargs) -> None:
            raise UnicodeDecodeError("utf-8", b"x", 0, 1, "decode error")

        monkeypatch.setattr("builtins.open", raise_decode)

        with pytest.raises(RuntimeError, match="Error loading dummy.csv"):
            extractor.extract()

    def test_extract_autodetect_encoding_success(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = CSVExtractor("dummy.csv", autodetect_encoding=True)
        attempted_encodings: list[str | None] = []

        def fake_open(
            path: object,
            newline: str = "",
            encoding: str | None = None,
        ) -> _ManagedStringIO:
            attempted_encodings.append(encoding)
            if encoding is None:
                raise UnicodeDecodeError("utf-8", b"x", 0, 1, "decode error")
            if encoding == "bad":
                raise UnicodeDecodeError("utf-8", b"x", 0, 1, "decode error")
            return _ManagedStringIO("id,body\nsource-1,hello\n")

        monkeypatch.setattr("builtins.open", fake_open)
        monkeypatch.setattr(
            csv_module,
            "detect_file_encodings",
            lambda _: [SimpleNamespace(encoding="bad"), SimpleNamespace(encoding="utf-8")],
        )

        docs = extractor.extract()

        assert len(docs) == 1
        assert docs[0].page_content == "id: source-1;body: hello"
        assert attempted_encodings == [None, "bad", "utf-8"]

    def test_extract_autodetect_encoding_all_attempts_fail_returns_empty(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = CSVExtractor("dummy.csv", autodetect_encoding=True)

        def always_raise[**P](*args: P.args, **kwargs: P.kwargs) -> None:
            raise UnicodeDecodeError("utf-8", b"x", 0, 1, "decode error")

        monkeypatch.setattr("builtins.open", always_raise)
        monkeypatch.setattr(csv_module, "detect_file_encodings", lambda _: [SimpleNamespace(encoding="bad")])

        assert extractor.extract() == []

    def test_read_from_file_re_raises_csv_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        extractor = CSVExtractor("dummy.csv")

        monkeypatch.setattr(pd, "read_csv", lambda *args, **kwargs: (_ for _ in ()).throw(csv.Error("bad csv")))

        with pytest.raises(csv.Error, match="bad csv"):
            extractor._read_from_file(io.StringIO("x"))
