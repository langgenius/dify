"""Excel document extractor used for RAG ingestion.

Supports cell hyperlinks for both `.xls` and `.xlsx`, and embedded worksheet images
for `.xlsx` files by converting them into markdown image links. Each extraction owns
distinct storage objects, while duplicate images at the same anchor within that
extraction share one upload.
"""

import hashlib
import logging
import mimetypes
import os
from typing import TypedDict, override
from urllib.parse import quote

import pandas as pd
from openpyxl import load_workbook

from core.rag.extractor.extractor_base import BaseExtractor
from core.rag.models.document import Document
from services.extraction.contracts import ExtractedImage, ImageWriter

logger = logging.getLogger(__name__)


class Candidate(TypedDict):
    idx: int
    count: int
    map: dict[int, str]


class SheetImageCandidate(TypedDict):
    anchor: tuple[int, int]
    content_hash: str
    identity_key: str
    image_bytes: bytes
    image_ext: str


class ExcelExtractor(BaseExtractor):
    """Load Excel files.

    Args:
        file_path: Path to the file to load.
    """

    _file_path: str
    _encoding: str | None
    _autodetect_encoding: bool
    _image_writer: ImageWriter | None

    def __init__(
        self,
        file_path: str,
        encoding: str | None = None,
        autodetect_encoding: bool = False,
        *,
        image_writer: ImageWriter | None = None,
    ):
        """Initialize with file path."""
        self._file_path = file_path
        self._encoding = encoding
        self._autodetect_encoding = autodetect_encoding
        self._image_writer = image_writer

    @override
    def extract(self) -> list[Document]:
        """Load from Excel file in xls or xlsx format using Pandas and openpyxl."""
        documents = []
        file_extension = os.path.splitext(self._file_path)[-1].lower()

        if file_extension == ".xlsx":
            # Worksheet drawing objects, including embedded images, are not available in read-only mode.
            wb = load_workbook(self._file_path, data_only=True)
            try:
                for sheet_name in wb.sheetnames:
                    sheet = wb[sheet_name]
                    header_row_idx, column_map, max_col_idx = self._find_header_and_columns(sheet)
                    if not column_map:
                        continue
                    start_row = header_row_idx + 1
                    sheet_image_map = (
                        self._extract_images_from_sheet(
                            sheet_name=sheet_name,
                            sheet=sheet,
                            valid_columns={column_idx + 1 for column_idx in column_map},
                            min_row=start_row,
                        )
                        if self._image_writer is not None
                        else {}
                    )
                    for row in sheet.iter_rows(min_row=start_row, max_col=max_col_idx, values_only=False):
                        page_content = []
                        row_has_content = False
                        for col_idx, cell in enumerate(row):
                            value = cell.value
                            if col_idx in column_map:
                                col_name = column_map[col_idx]
                                if hasattr(cell, "hyperlink") and cell.hyperlink:
                                    target = getattr(cell.hyperlink, "target", None)
                                    if target:
                                        display_value = value if value is not None and str(value).strip() else target
                                        value = f"[{display_value}]({target})"
                                cell_row = getattr(cell, "row", None)
                                cell_column = getattr(cell, "column", None)
                                image_links = (
                                    sheet_image_map.get((cell_row, cell_column), [])
                                    if isinstance(cell_row, int) and isinstance(cell_column, int)
                                    else []
                                )
                                if value is None:
                                    value = ""
                                elif not isinstance(value, str):
                                    value = str(value)
                                if image_links:
                                    value = " ".join(filter(None, [value, " ".join(image_links)]))
                                value = value.strip()
                                if value:
                                    row_has_content = True
                                value = value.replace('"', '\\"')
                                page_content.append(f'"{col_name}":"{value}"')
                        if row_has_content and page_content:
                            documents.append(
                                Document(page_content=";".join(page_content), metadata={"source": self._file_path})
                            )
            finally:
                wb.close()

        elif file_extension == ".xls":
            excel_file = pd.ExcelFile(self._file_path, engine="xlrd")
            for excel_sheet_name in excel_file.sheet_names:
                df = excel_file.parse(sheet_name=excel_sheet_name)
                df.dropna(how="all", inplace=True)
                links = self._xls_web_links(excel_file, excel_sheet_name)

                for row_idx, series_row in df.iterrows():
                    page_content = []
                    for col_idx, (k, v) in enumerate(series_row.items()):
                        if pd.notna(v):
                            # dropna preserves the original index even across empty rows.
                            url = links.get((row_idx, col_idx)) if isinstance(row_idx, int) else None
                            value = str(v)
                            if url:
                                value = f"[{value}]({url})"
                            # Escape embedded double quotes like the .xlsx branch
                            # does, so quoted cell values do not corrupt the row.
                            value = value.replace('"', '\\"')
                            page_content.append(f'"{k}":"{value}"')
                    documents.append(
                        Document(page_content=";".join(page_content), metadata={"source": self._file_path})
                    )
        else:
            raise ValueError(f"Unsupported file extension: {file_extension}")

        return documents

    @staticmethod
    def _xls_web_links(excel_file: pd.ExcelFile, sheet_name: str) -> dict[tuple[int, int], str]:
        """Read native web links for a sheet parsed with the default header.

        Return HTTP(S) targets keyed by DataFrame row and column without opening them.
        A reader without workbook metadata yields no links. Sheet read errors propagate.
        """
        if not hasattr(excel_file, "book"):
            return {}
        sheet = excel_file.book.sheet_by_name(sheet_name)
        urls: dict[tuple[int, int], str] = {}
        for (row, col), link in sheet.hyperlink_map.items():
            target = link.url_or_path
            if link.type == "url" and isinstance(target, str) and target.lower().startswith(("https://", "http://")):
                if link.textmark and "#" not in target:
                    fragment = quote(link.textmark.removeprefix("#"), safe="/?:@!$&'*,;=+%")
                    target = f"{target}#{fragment}"
                # xlrd counts the header as row zero. Pandas starts at the first data row.
                urls[row - 1, col] = target
        return urls

    def _extract_images_from_sheet(
        self, sheet_name: str, sheet, valid_columns: set[int], min_row: int
    ) -> dict[tuple[int, int], list[str]]:
        """
        Extract embedded worksheet images and map them to their anchor cell.

        Duplicate images at the same anchor share one upload within this extraction.
        Physical ownership is delegated to the caller-provided image writer.
        """
        if self._image_writer is None:
            return {}

        images = getattr(sheet, "_images", None) or []
        image_candidates: list[SheetImageCandidate] = []

        for image in images:
            marker = getattr(getattr(image, "anchor", None), "_from", None)
            row_idx = getattr(marker, "row", None)
            col_idx = getattr(marker, "col", None)
            if row_idx is None or col_idx is None:
                continue
            if row_idx + 1 < min_row or col_idx + 1 not in valid_columns:
                continue

            image_bytes = self._get_image_bytes(image)
            if not image_bytes:
                continue

            image_ext = self._get_image_extension(image)
            if not image_ext:
                continue

            anchor_row = row_idx + 1
            anchor_column = col_idx + 1
            content_hash = self._hash_image_bytes(image_bytes)
            image_candidates.append(
                {
                    "anchor": (anchor_row, anchor_column),
                    "content_hash": content_hash,
                    "identity_key": self._build_image_identity_key(
                        sheet_name=sheet_name,
                        anchor_row=anchor_row,
                        anchor_column=anchor_column,
                        content_hash=content_hash,
                        image_ext=image_ext,
                    ),
                    "image_bytes": image_bytes,
                    "image_ext": image_ext,
                }
            )

        if not image_candidates:
            return {}

        image_map: dict[tuple[int, int], list[str]] = {}
        preview_urls_by_identity: dict[str, str] = {}
        for candidate in image_candidates:
            identity_key = candidate["identity_key"]
            preview_url = preview_urls_by_identity.get(identity_key)
            if preview_url is None:
                mime_type, _ = mimetypes.guess_type(f"image.{candidate['image_ext']}")
                image = ExtractedImage(
                    content=candidate["image_bytes"],
                    extension=candidate["image_ext"],
                    mime_type=mime_type or "",
                )
                preview_url = self._image_writer.write(image).preview_url
                preview_urls_by_identity[identity_key] = preview_url

            image_map.setdefault(candidate["anchor"], []).append(f"![image]({preview_url})")

        return image_map

    @staticmethod
    def _hash_image_bytes(image_bytes: bytes) -> str:
        """Return a stable content hash for extracted image bytes."""
        return hashlib.sha256(image_bytes).hexdigest()

    @staticmethod
    def _build_image_identity_key(
        *,
        sheet_name: str,
        anchor_row: int,
        anchor_column: int,
        content_hash: str,
        image_ext: str,
    ) -> str:
        """Build a deterministic identity used to deduplicate images within one extraction."""
        normalized_ext = image_ext.strip().lower()
        sheet_hash = hashlib.sha256(sheet_name.encode("utf-8")).hexdigest()[:16]
        return f"{sheet_hash}_r{anchor_row}_c{anchor_column}_{content_hash}.{normalized_ext}"

    def _get_image_bytes(self, image) -> bytes | None:
        """Return embedded image bytes from an openpyxl image object."""
        data_loader = getattr(image, "_data", None)
        if not callable(data_loader):
            return None

        try:
            data = data_loader()
            if isinstance(data, bytes):
                return data
            if isinstance(data, bytearray):
                return bytes(data)
            logger.warning("Unexpected embedded image payload type: %s", type(data).__name__)
            return None
        except Exception:
            logger.warning("Failed to read embedded image bytes from Excel sheet", exc_info=True)
            return None

    def _get_image_extension(self, image) -> str | None:
        """Resolve an image extension from openpyxl metadata."""
        image_format = getattr(image, "format", None)
        if isinstance(image_format, str) and image_format.strip():
            return image_format.strip().lower()

        image_path = getattr(image, "path", None)
        if isinstance(image_path, str):
            _, extension = os.path.splitext(image_path)
            if extension:
                return extension.lstrip(".").lower()

        return None

    def _find_header_and_columns(self, sheet, scan_rows=10) -> tuple[int, dict[int, str], int]:
        """
        Scan first N rows to find the most likely header row.
        Returns:
            header_row_idx: 1-based index of the header row
            column_map: Dict mapping 0-based column index to column name
            max_col_idx: 1-based index of the last valid column (for iter_rows boundary)
        """
        # Store potential candidates: (row_index, non_empty_count, column_map)
        candidates: list[Candidate] = []

        # Limit scan to avoid performance issues on huge files
        # We iterate manually to control the read scope
        for current_row_idx, row in enumerate(sheet.iter_rows(min_row=1, max_row=scan_rows, values_only=True), start=1):
            # Filter out empty cells and build a temp map for this row
            # col_idx is 0-based
            row_map = {}
            for col_idx, cell_value in enumerate(row):
                if cell_value is not None and str(cell_value).strip():
                    row_map[col_idx] = str(cell_value).strip().replace('"', '\\"')

            if not row_map:
                continue

            non_empty_count = len(row_map)

            # Header selection heuristic (implemented):
            # - Prefer the first row with at least 2 non-empty columns.
            # - Fallback: choose the row with the most non-empty columns
            #   (tie-breaker: smaller row index).
            candidates.append({"idx": current_row_idx, "count": non_empty_count, "map": row_map})

        if not candidates:
            return 0, {}, 0

        # Choose the best candidate header row.

        best_candidate: Candidate | None = None

        # Strategy: prefer the first row with >= 2 non-empty columns; otherwise fallback.

        for cand in candidates:
            if cand["count"] >= 2:
                best_candidate = cand
                break

        # Fallback: if no row has >= 2 columns, or all have 1, just take the one with max columns
        if not best_candidate:
            # Sort by count desc, then index asc
            candidates.sort(key=lambda x: (-x["count"], x["idx"]))
            best_candidate = candidates[0]

        # Determine max_col_idx (1-based for openpyxl)
        # It is the index of the last valid column in our map + 1
        max_col_idx = max(best_candidate["map"].keys()) + 1

        return best_candidate["idx"], best_candidate["map"], max_col_idx
