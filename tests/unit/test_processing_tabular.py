"""Unit tests for the tabular readers: xlsx, xls, csv, header detection, text."""

import re
import zipfile
from pathlib import Path

import openpyxl
import pandas
import pytest

from docintel.core.errors import CorruptFile, EmptyDocument, UnsupportedFileType
from docintel.ingestion.sniff import DocType
from docintel.processing import tabular as tabular_module
from docintel.processing.tabular import (
    detect_header_row,
    read_csv,
    read_tabular,
    read_xls,
    read_xlsx,
    render_table_text,
)
from docintel.processing.types import SheetTable

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_multi_sheet_xlsx_builds_tables_and_records_empty_sheets() -> None:
    doc = read_xlsx(FIXTURES / "multi_sheet.xlsx")
    assert [table.sheet_name for table in doc.tables] == ["Invoice", "Items", "Merged"]
    assert doc.empty_sheets == ("Empty",)
    invoice = doc.tables[0]
    assert invoice.header_row == 1  # the title row above the header is skipped
    assert invoice.columns == ("Item", "Qty", "Price")
    assert invoice.rows == (("Widget", "2", "19.99"), ("Gadget", "1", "125"))
    assert invoice.row_count == 2
    items = doc.tables[1]
    assert items.header_row == 0
    assert items.columns == ("SKU", "Amount")
    assert items.rows == (("A-1", "42.5"),)


def test_merged_header_row_needs_forward_fill_to_be_detected() -> None:
    doc = read_xlsx(FIXTURES / "multi_sheet.xlsx")
    merged = doc.tables[2]
    # raw header row is only 1/3 non-empty; forward-fill makes detection succeed
    assert merged.header_row == 1
    assert merged.columns == ("Details", "col_2", "col_3")  # raw cells, no duplicates
    assert merged.rows == (("Widget", "2", "19.99"),)
    assert merged.row_count == 1


def test_latin1_csv_decodes_accents_and_sniffs_semicolon() -> None:
    table = read_csv(FIXTURES / "latin1.csv").tables[0]
    assert table.columns == ("Client", "Ville", "Montant")
    assert table.header_row == 0
    assert table.row_count == 2
    # exact accents prove the decoder did not settle for a wrong single-byte map
    assert table.rows[0] == ("Éléphant SAS", "été à Paris", "1234,56")


def test_csv_preserves_carriage_returns_inside_quoted_fields(tmp_path: Path) -> None:
    path = tmp_path / "carriage.csv"
    path.write_bytes(b'Name,Notes\rAlice,"line one\rline two"\r')

    table = read_csv(path).tables[0]

    assert table.columns == ("Name", "Notes")
    assert table.rows == (("Alice", "line one\rline two"),)


def test_utf8_csv_reads_with_default_comma(tmp_path: Path) -> None:
    path = tmp_path / "utf8.csv"
    path.write_text("Name,Amount\nÜnïcödé,42\n", encoding="utf-8")
    table = read_csv(path).tables[0]
    assert table.columns == ("Name", "Amount")
    assert table.rows == (("Ünïcödé", "42"),)


def test_corrupt_xlsx_raises_corrupt_file() -> None:
    with pytest.raises(CorruptFile):
        read_xlsx(FIXTURES / "corrupt.xlsx")


def test_zero_byte_csv_raises_empty_document(tmp_path: Path) -> None:
    path = tmp_path / "empty.csv"
    path.write_bytes(b"")
    with pytest.raises(EmptyDocument):
        read_csv(path)


def test_header_only_csv_yields_zero_rows(tmp_path: Path) -> None:
    path = tmp_path / "header.csv"
    path.write_text("Name,Amount\n", encoding="utf-8")
    table = read_csv(path).tables[0]
    assert table.columns == ("Name", "Amount")
    assert table.row_count == 0
    assert table.rows == ()


def test_csv_without_numeric_row_falls_back_to_first_row(tmp_path: Path) -> None:
    path = tmp_path / "plain.csv"
    path.write_text("Name,Country\nAlice,FR\nBob,DE\n", encoding="utf-8")
    table = read_csv(path).tables[0]
    assert table.header_row == 0
    assert table.row_count == 2
    assert table.rows[0] == ("Alice", "FR")


def test_xls_reader_builds_tables_and_records_empty_sheets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frame = pandas.DataFrame(
        [
            ["Invoice", "", "Total"],
            ["ACME", "", 1234.5],
            ["Globex", "", 99.0],
            ["Initech", "", float("nan")],
            ["Umbrella", "", pandas.NaT],
        ],
        dtype=object,
    )
    blank = pandas.DataFrame()
    monkeypatch.setattr(
        pandas,
        "read_excel",
        lambda *_args, **_kwargs: {"Sheet1": frame, "Blank": blank},
    )
    doc = read_xls(FIXTURES / "latin1.csv")  # path never opened: read_excel is mocked
    assert doc.empty_sheets == ("Blank",)
    table = doc.tables[0]
    assert table.columns == ("Invoice", "col_2", "Total")
    assert table.rows == (
        ("ACME", "", "1234.5"),
        ("Globex", "", "99"),
        ("Initech", "", ""),
        ("Umbrella", "", ""),
    )
    assert table.row_count == 4


def test_xls_preserves_raw_headers_and_leading_zero_identifiers() -> None:
    table = read_xls(FIXTURES / "leading_zero.xls").tables[0]

    assert table.columns == ("Invoice", "col_2", "Total")
    assert table.rows == (("00123", "Widget", "42"),)


def test_xlsx_rejects_dimensions_that_would_expand_too_far(tmp_path: Path) -> None:
    path = tmp_path / "sparse.xlsx"
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    assert worksheet is not None
    worksheet.cell(row=1_000_001, column=1, value="distant")
    workbook.save(path)

    with pytest.raises(CorruptFile, match="cell limit"):
        read_xlsx(path)


def test_xlsx_limits_iteration_when_dimensions_are_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_path = tmp_path / "with-dimensions.xlsx"
    workbook = openpyxl.Workbook()
    worksheet = workbook.active
    assert worksheet is not None
    worksheet["A10"] = "distant"
    workbook.save(source_path)

    path = tmp_path / "without-dimensions.xlsx"
    with (
        zipfile.ZipFile(source_path) as source,
        zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for item in source.infolist():
            contents = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                contents = re.sub(rb"<dimension[^>]*/>", b"", contents)
                assert b"<dimension" not in contents
            target.writestr(item, contents)

    monkeypatch.setattr(tabular_module, "_MAX_XLSX_CELLS", 5)
    with pytest.raises(CorruptFile, match="cell limit"):
        read_xlsx(path)


def test_render_table_text() -> None:
    table = SheetTable(
        sheet_name="csv",
        header_row=0,
        columns=("Item", "Qty"),
        rows=(("Widget", "2"),),
        row_count=1,
    )
    assert render_table_text(table) == "Item=Widget; Qty=2"


def test_detect_header_row_prefers_filled_merged_rows() -> None:
    rows = [
        ["Quarterly Report", "", ""],
        ["Item", "", ""],
        ["Widget", "2", "19.99"],
    ]
    assert detect_header_row(rows) == 1


def test_detect_header_row_skips_sparse_rows() -> None:
    rows = [["", "", "Note"], ["Name", "Amount"], ["Alice", "1,5"]]
    # leading blanks are not filled, so the first row stays below 60%
    assert detect_header_row(rows) == 1


def test_detect_header_row_falls_back_to_first_row() -> None:
    assert detect_header_row([["Name"], ["Alice"], ["Bob"]]) == 0


def test_read_tabular_dispatches_and_rejects_non_tabular() -> None:
    doc = read_tabular(FIXTURES / "latin1.csv", DocType.CSV)
    assert len(doc.tables) == 1
    with pytest.raises(UnsupportedFileType):
        read_tabular(FIXTURES / "digital.pdf", DocType.PDF)
