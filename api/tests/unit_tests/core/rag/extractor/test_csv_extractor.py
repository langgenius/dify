import csv
import io
import json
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

        assert docs[0].page_content == "value: 123;body: nan"
        assert csv_args == {"sep": ";", "dtype": {"value": int}, "keep_default_na": True}

    def test_extract_preserves_distinct_integer_ids_and_row_labels(self, tmp_path: Path) -> None:
        file_path = tmp_path / "numeric.csv"
        file_path.write_text(
            "group,label,id,score\na,row-a,9007199254740992,0.5\na,row-b,9007199254740993,0.5\n",
            encoding="utf-8",
        )
        docs = CSVExtractor(
            str(file_path),
            encoding="utf-8",
            source_column="id",
            csv_args={"index_col": ["group", "label"], "dtype": {"id": "int64", "score": "float64"}},
        ).extract()

        assert [doc.page_content for doc in docs] == [
            "id: 9007199254740992;score: 0.5",
            "id: 9007199254740993;score: 0.5",
        ]
        assert [doc.metadata for doc in docs] == [
            {"source": 9007199254740992, "row": ("a", "row-a")},
            {"source": 9007199254740993, "row": ("a", "row-b")},
        ]
        assert [json.loads(doc.model_dump_json())["metadata"] for doc in docs] == [
            {"source": 9007199254740992, "row": ["a", "row-a"]},
            {"source": 9007199254740993, "row": ["a", "row-b"]},
        ]

    def test_extract_preserves_rows_with_index_only(self, tmp_path: Path) -> None:
        file_path = tmp_path / "index_only.csv"
        file_path.write_text("label\nrow-a\nrow-b\n", encoding="utf-8")

        docs = CSVExtractor(str(file_path), encoding="utf-8", csv_args={"index_col": "label"}).extract()

        assert [doc.page_content for doc in docs] == ["", ""]
        assert [doc.metadata for doc in docs] == [{"source": "", "row": "row-a"}, {"source": "", "row": "row-b"}]

    def test_extract_preserves_float32_rendering(self, tmp_path: Path) -> None:
        file_path = tmp_path / "float.csv"
        file_path.write_text("score\n0.1\n", encoding="utf-8")

        docs = CSVExtractor(str(file_path), encoding="utf-8", csv_args={"dtype": "float32"}).extract()

        assert docs[0].page_content == "score: 0.1"
        assert docs[0].metadata == {"source": "", "row": 0}

    @pytest.mark.parametrize(
        ("csv_text", "dtypes", "source_column", "expected_source", "expected_content"),
        [
            (
                "score,value\n0.1,7\n",
                {"score": "float32", "value": "int64"},
                "score",
                0.10000000149011612,
                "score: 0.1;value: 7",
            ),
            (
                "score,value\n0.1,text\n",
                {"score": "float32", "value": str},
                "score",
                0.10000000149011612,
                "score: 0.1;value: text",
            ),
            (
                "flag,value\nTrue,text\n",
                {"flag": bool, "value": str},
                "flag",
                True,
                "flag: True;value: text",
            ),
            (
                "score,value\n0.125,7\n",
                {"score": "float64", "value": "int64"},
                "score",
                0.125,
                "score: 0.125;value: 7",
            ),
        ],
    )
    def test_extract_preserves_numeric_and_boolean_source_json(
        self,
        tmp_path: Path,
        csv_text: str,
        dtypes: dict[str, str | type],
        source_column: str,
        expected_source: float | bool,
        expected_content: str,
    ) -> None:
        file_path = tmp_path / "source.csv"
        file_path.write_text(csv_text, encoding="utf-8")
        doc = CSVExtractor(
            str(file_path), encoding="utf-8", source_column=source_column, csv_args={"dtype": dtypes}
        ).extract()[0]

        source = json.loads(doc.model_dump_json())["metadata"]["source"]
        assert type(source) is type(expected_source)
        assert source == expected_source
        assert doc.page_content == expected_content

    def test_extract_preserves_nullable_dtypes_and_missing_values(self, tmp_path: Path) -> None:
        file_path = tmp_path / "nullable.csv"
        file_path.write_text("id,score\n42,NA\nNA,0.25\n", encoding="utf-8")
        docs = CSVExtractor(
            str(file_path),
            encoding="utf-8",
            csv_args={"dtype": {"id": "Int64", "score": "Float64"}, "keep_default_na": True},
        ).extract()

        assert [doc.page_content for doc in docs] == ["id: 42;score: <NA>", "id: <NA>;score: 0.25"]

    @pytest.mark.parametrize("dtype", ["Float32", "Float64", "Int32", "Int64", "UInt64", "boolean", "string"])
    def test_extract_preserves_missing_nullable_source_json(self, tmp_path: Path, dtype: str) -> None:
        file_path = tmp_path / "missing.csv"
        file_path.write_text("label,id,body\nrow-a,NA,text\n", encoding="utf-8")
        doc = CSVExtractor(
            str(file_path),
            encoding="utf-8",
            source_column="id",
            csv_args={"index_col": "label", "dtype": {"id": dtype, "body": str}, "keep_default_na": True},
        ).extract()[0]

        assert json.loads(doc.model_dump_json())["metadata"] == {"source": None, "row": "row-a"}
        assert doc.page_content == "id: <NA>;body: text"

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
