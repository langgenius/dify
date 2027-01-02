"""Abstract interface for document loader implementations."""

import csv
from typing import Any, override

import pandas as pd

from core.rag.extractor.extractor_base import BaseExtractor
from core.rag.extractor.helpers import detect_file_encodings
from core.rag.models.document import Document


class CSVExtractor(BaseExtractor):
    """Load CSV files.


    Args:
        file_path: Path to the file to load.
    """

    def __init__(
        self,
        file_path: str,
        encoding: str | None = None,
        autodetect_encoding: bool = False,
        source_column: str | None = None,
        csv_args: dict[str, Any] | None = None,
    ):
        """Initialize with file path."""
        self._file_path = file_path
        self._encoding = encoding
        self._autodetect_encoding = autodetect_encoding
        self.source_column = source_column
        # Preserve source text for indexing unless the caller requests type or NA conversion.
        self.csv_args: dict[str, Any] = {"dtype": str, "keep_default_na": False, **(csv_args or {})}

    @override
    def extract(self) -> list[Document]:
        """Load data into document objects."""
        docs = []
        try:
            with open(self._file_path, newline="", encoding=self._encoding) as csvfile:
                docs = self._read_from_file(csvfile)
        except UnicodeDecodeError as e:
            if self._autodetect_encoding:
                detected_encodings = detect_file_encodings(self._file_path)
                for encoding in detected_encodings:
                    try:
                        with open(self._file_path, newline="", encoding=encoding.encoding) as csvfile:
                            docs = self._read_from_file(csvfile)
                        break
                    except UnicodeDecodeError:
                        continue
            else:
                raise RuntimeError(f"Error loading {self._file_path}") from e

        return docs

    def _read_from_file(self, csvfile) -> list[Document]:
        """Parse an open CSV file object into one ``Document`` per DataFrame row.

        Preconditions:
            ``csvfile`` is a readable text stream accepted by ``pandas.read_csv``.
            If ``self.source_column`` is truthy, it must match an exact column label.
        Postconditions:
            Returns documents in row order preserving per-column values without
            row-wise ``iterrows()`` coercion and keeping the original DataFrame
            index label in ``metadata["row"]``.
            Raises ``ValueError`` if ``self.source_column`` is not found.
        """
        docs = []
        try:
            df = pd.read_csv(csvfile, on_bad_lines="skip", **self.csv_args)

            source_col_idx: int | None = None
            if self.source_column:
                try:
                    source_col_idx = list(df.columns).index(self.source_column)
                except ValueError:
                    raise ValueError(f"Source column '{self.source_column}' not found in CSV file.") from None

            column_labels = [str(col).strip() for col in df.columns]

            # Iterate over column-preserving tuples instead of df.iterrows(), which
            # builds a single-dtype Series per row and silently casts int64 to float64
            # when mixed with float columns.
            for row_index, *values in df.itertuples(index=True, name=None):
                content = ";".join(
                    f"{col_label}: {str(value).strip()}" for col_label, value in zip(column_labels, values, strict=True)
                )
                source = values[source_col_idx] if source_col_idx is not None else ""
                metadata = {"source": source, "row": row_index}
                docs.append(Document(page_content=content, metadata=metadata))
        except csv.Error as e:
            raise e

        return docs
