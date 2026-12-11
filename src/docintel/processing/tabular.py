"""Spreadsheet readers: xlsx, xls and csv -> SheetTable values plus search text.

Every cell is converted to ``str`` immediately (numbers keep their shortest
form, dates their ISO form); formulas are never evaluated and unknown content
stays an empty string rather than a guess.
"""

import csv
import io
import math
import struct
import zipfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Final

import charset_normalizer
import openpyxl
import pandas
from xlrd.biffh import XLRDError

from docintel.core.errors import CorruptFile, EmptyDocument, UnsupportedFileType
from docintel.core.numbers import parse_amount
from docintel.ingestion.sniff import DocType
from docintel.processing.types import SheetTable, TabularDocument

#: Errors that openpyxl, pandas and xlrd raise for unreadable workbooks.
READ_ERRORS: Final = (
    zipfile.BadZipFile,
    KeyError,
    IndexError,
    OSError,
    RuntimeError,
    SyntaxError,
    ValueError,
    struct.error,
    XLRDError,
)
#: Single-byte encodings considered safe first when UTF-8 does not decode.
_WESTERN_ENCODINGS: Final = frozenset(
    {"ascii", "utf_8", "cp1252", "iso8859_1", "iso8859_15", "latin_1", "latin1"}
)
#: How much text the CSV delimiter sniffer sees at most.
_SNIFF_SAMPLE_CHARS: Final = 32_768
#: Bound rectangular expansion when a workbook declares distant populated cells.
_MAX_XLSX_CELLS: Final = 1_000_000


def read_tabular(path: str | Path, doc_type: DocType) -> TabularDocument:
    """Dispatch to the reader that matches the sniffed document type."""
    if doc_type is DocType.XLSX:
        return read_xlsx(path)
    if doc_type is DocType.XLS:
        return read_xls(path)
    if doc_type is DocType.CSV:
        return read_csv(path)
    raise UnsupportedFileType(f"{doc_type} is not a tabular format")


def read_xlsx(path: str | Path) -> TabularDocument:
    """Read every sheet of an xlsx workbook as strings (formulas never run)."""
    try:
        workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except READ_ERRORS as exc:
        raise CorruptFile(f"cannot read xlsx: {exc}") from exc
    tables: list[SheetTable] = []
    empty_sheets: list[str] = []
    try:
        for worksheet in workbook.worksheets:
            if (worksheet.max_row or 0) * (worksheet.max_column or 0) > _MAX_XLSX_CELLS:
                raise CorruptFile(f"xlsx sheet {worksheet.title!r} exceeds the cell limit")
            unknown_dimensions = worksheet.max_row is None or worksheet.max_column is None
            rows: list[list[str]] = []
            iterated_cells = 0
            for row in worksheet.iter_rows(values_only=True):
                if unknown_dimensions:
                    # Empty rows still consume memory when metadata omits the sheet bounds.
                    iterated_cells += max(1, len(row))
                    if iterated_cells > _MAX_XLSX_CELLS:
                        raise CorruptFile(f"xlsx sheet {worksheet.title!r} exceeds the cell limit")
                rows.append([_cell(value) for value in row])
            table = _to_table(worksheet.title, rows)
            if table is None:
                empty_sheets.append(worksheet.title)
            else:
                tables.append(table)
    except READ_ERRORS as exc:
        raise CorruptFile(f"cannot read xlsx: {exc}") from exc
    finally:
        workbook.close()
    if not tables and not empty_sheets:
        raise EmptyDocument("workbook has no sheets")
    return TabularDocument(tables=tuple(tables), empty_sheets=tuple(empty_sheets))


def read_xls(path: str | Path) -> TabularDocument:
    """Read every sheet of a legacy .xls workbook as strings."""
    try:
        frames = pandas.read_excel(
            str(path),
            sheet_name=None,
            engine="xlrd",
            header=None,
            dtype=object,
            keep_default_na=False,
        )
    except READ_ERRORS as exc:
        raise CorruptFile(f"cannot read xls: {exc}") from exc
    tables: list[SheetTable] = []
    empty_sheets: list[str] = []
    for sheet_name, frame in frames.items():
        rows = [
            [_cell(value) for value in record]
            for record in frame.itertuples(index=False, name=None)
        ]
        table = _to_table(str(sheet_name), rows)
        if table is None:
            empty_sheets.append(str(sheet_name))
        else:
            tables.append(table)
    if not tables and not empty_sheets:
        raise EmptyDocument("workbook has no sheets")
    return TabularDocument(tables=tuple(tables), empty_sheets=tuple(empty_sheets))


def read_csv(path: str | Path) -> TabularDocument:
    """Decode a CSV (UTF-8 first, then Western single-byte detection) and read it."""
    text = _decode(Path(path).read_bytes())
    try:
        dialect = csv.Sniffer().sniff(text[:_SNIFF_SAMPLE_CHARS], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    try:
        rows = [row for row in csv.reader(io.StringIO(text, newline=""), dialect)]
    except csv.Error as exc:
        raise CorruptFile(f"cannot read csv: {exc}") from exc
    if not _has_content(rows):
        raise EmptyDocument("csv has no rows")
    table = _to_table(DocType.CSV.value, rows)
    if table is None:  # unreachable: _has_content just passed, keeps type-narrowing
        raise EmptyDocument("csv has no rows")
    return TabularDocument(tables=(table,), empty_sheets=())


def detect_header_row(rows: Sequence[Sequence[str]]) -> int:
    """Index of the first header-like row; ``0`` when nothing matches.

    A header row has at least 60% non-empty cells (after forward-filling
    merged cells) and a following row with at least one numeric-looking cell.
    """
    for index in range(len(rows) - 1):
        candidate = _forward_fill(rows[index])
        if not candidate:
            continue
        non_empty = sum(1 for cell in candidate if cell.strip())
        if non_empty * 100 < 60 * len(candidate):
            continue
        if any(_is_numeric_like(cell) for cell in rows[index + 1]):
            return index
    return 0


def render_table_text(table: SheetTable) -> str:
    """Search rendering: one ``col=value; col=value`` line per row."""
    return "\n".join(
        "; ".join(f"{column}={value}" for column, value in zip(table.columns, row, strict=True))
        for row in table.rows
    )


def _to_table(sheet_name: str, rows: list[list[str]]) -> SheetTable | None:
    """Build a SheetTable with detected header; ``None`` for content-free sheets."""
    if not _has_content(rows):
        return None
    header_index = detect_header_row(rows)
    width = max(len(row) for row in rows)
    header = _pad(rows[header_index], width)
    columns = tuple(cell.strip() or f"col_{i + 1}" for i, cell in enumerate(header))
    data_rows = tuple(
        tuple(row)
        for row in (_pad(item, width) for item in rows[header_index + 1 :])
        if any(cell.strip() for cell in row)
    )
    return SheetTable(
        sheet_name=sheet_name,
        header_row=header_index,
        columns=columns,
        rows=data_rows,
        row_count=len(data_rows),
    )


def _pad(row: Sequence[str], width: int) -> list[str]:
    return list(row) + [""] * (width - len(row))


def _forward_fill(row: Sequence[str]) -> list[str]:
    """Carry the last non-empty cell across blanks (merged header cells)."""
    filled: list[str] = []
    last = ""
    for cell in row:
        stripped = cell.strip()
        if stripped:
            last = stripped
        filled.append(stripped or last)
    return filled


def _has_content(rows: Sequence[Sequence[str]]) -> bool:
    return any(cell.strip() for row in rows for cell in row)


def _is_numeric_like(cell: str) -> bool:
    try:
        parse_amount(cell)
    except ValueError:
        return False
    return bool(cell.strip())


def _cell(value: object) -> str:
    """Render one cell as text without inventing anything."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, datetime):
        if value != value:  # pandas NaT is not equal to itself
            return ""
        if (value.hour, value.minute, value.second, value.microsecond) == (0, 0, 0, 0):
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    return str(value)


def _decode(raw: bytes) -> str:
    """UTF-8 first; otherwise the best Western single-byte match, then latin-1."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    matches = sorted(
        charset_normalizer.from_bytes(raw), key=lambda match: match.coherence, reverse=True
    )
    for match in matches:
        if match.encoding.lower() in _WESTERN_ENCODINGS:
            return str(match)
    if matches:
        return str(matches[0])
    return raw.decode("latin-1")
