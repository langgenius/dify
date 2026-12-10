"""Prepare positional segment CSV records for a single batch write."""

import csv
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from itertools import chain

from services.knowledge.entities.segments import SegmentUpdateArgs
from services.knowledge.segments.contracts import SegmentImportIssue

# Keep poll responses bounded while counting every rejected record.
_MAX_REPORTED_ISSUES = 100
_INVALID_UTF8 = re.compile(r"[\udc80-\udcff]")


@dataclass
class PreparedSegmentImport:
    values: list[SegmentUpdateArgs] = field(default_factory=list)
    errors: list[SegmentImportIssue] = field(default_factory=list)
    failed_count: int = 0

    def reject(self, issue: SegmentImportIssue) -> None:
        """Count a rejected data record and retain the first errors in file order."""
        self.failed_count += 1
        if len(self.errors) < _MAX_REPORTED_ISSUES:
            self.errors.append(issue)
        elif self.failed_count == _MAX_REPORTED_ISSUES + 1:
            self.errors.append(SegmentImportIssue(message=f"Showing the first {_MAX_REPORTED_ISSUES} row errors."))


def _records(lines: Iterable[str]) -> Iterator[tuple[int, list[str] | SegmentImportIssue]]:
    """Read UTF-8 lines decoded with surrogateescape. Report each record's first physical line."""
    remaining = iter(lines)
    line_number = 1
    for first_line in remaining:
        start = line_number
        if not first_line or first_line.isspace():
            line_number += 1
        else:
            # Only skip whitespace at a record boundary. The reader consumes any
            # continuation lines itself, including blank lines inside quoted fields.
            reader = csv.reader(chain((first_line,), remaining), strict=True)
            try:
                cells = next(reader)
            except csv.Error as error:
                yield start, SegmentImportIssue(row=start, message=f"Invalid CSV: {error}.")
            else:
                if any(_INVALID_UTF8.search(cell) for cell in cells):
                    yield start, SegmentImportIssue(row=start, message="Invalid UTF-8. Save the CSV as UTF-8.")
                else:
                    yield start, cells
            line_number += reader.line_num


def prepare_segment_csv(
    lines: Iterable[str], *, doc_form: str, validate: Callable[[Mapping[str, object], str], SegmentUpdateArgs]
) -> PreparedSegmentImport:
    """Read a CSV with a header. Preserve valid values in order and locate rejected records."""
    batch = PreparedSegmentImport()
    records = _records(lines)
    # Templates have localized headers. Keep the existing positional column contract.
    header_line, header = next(records, (1, None))
    if header is None:
        batch.errors.append(SegmentImportIssue(row=None, message="The CSV file is empty."))
        return batch

    qa = doc_form == "qa_model"
    if isinstance(header, SegmentImportIssue) or (qa and len(header) < 2):
        issue = (
            header
            if isinstance(header, SegmentImportIssue)
            else SegmentImportIssue(row=header_line, message="The header must include question and answer columns.")
        )
        batch.errors.append(issue)
        batch.failed_count = sum(1 for _ in records)
        return batch

    for line, record in records:
        if isinstance(record, SegmentImportIssue):
            batch.reject(record)
        elif len(record) > len(header):
            batch.reject(SegmentImportIssue(row=line, message="More columns than the CSV header."))
        elif any("\x00" in cell for cell in record[: 2 if qa else 1]):
            batch.reject(SegmentImportIssue(row=line, message="Segment text cannot contain a NUL character."))
        else:
            values = {"content": record[0] if record else ""}
            if qa:
                values["answer"] = record[1] if len(record) > 1 else ""
            try:
                batch.values.append(validate(values, doc_form))
            except ValueError as error:
                batch.reject(SegmentImportIssue(row=line, message=str(error)))
    if not batch.values and not batch.errors:
        batch.errors.append(SegmentImportIssue(row=header_line, message="The CSV contains a header but no data rows."))
    return batch
