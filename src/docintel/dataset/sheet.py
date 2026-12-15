"""Render invoice sheets as XLSX or CSV tables."""

from csv import writer
from io import BytesIO, StringIO

import openpyxl

from docintel.dataset.models import GeneratedInvoice

MONEY_HEADERS: tuple[str, ...] = ("Description", "Qty", "Unit price", "Line total")


def rows_for(invoice: GeneratedInvoice) -> list[list[object]]:
    """Header block, item table and totals as plain rows shared by XLSX and CSV."""

    rendered = invoice.rendered
    rows: list[list[object]] = [
        ["Supplier", rendered.supplier_name],
        ["Invoice No.", rendered.invoice_number or "not stated"],
        ["Invoice date", rendered.invoice_date],
        ["Bill to", rendered.customer_name],
        ["Currency", rendered.currency_code],
        [],
        list(MONEY_HEADERS),
    ]
    for line in rendered.lines:
        rows.append([line.description, int(line.quantity), line.unit_price, line.line_total])
    rows.extend(
        [
            [],
            ["Subtotal", "", "", rendered.subtotal],
            [f"Tax {rendered.tax_rate_percent}", "", "", rendered.tax],
            ["Total", "", "", rendered.total],
        ]
    )
    return rows


def render_xlsx(invoice: GeneratedInvoice) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None  # noqa: S101 - openpyxl always creates one sheet
    sheet.title = invoice.gold.doc_id
    for row in rows_for(invoice):
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def render_csv(invoice: GeneratedInvoice) -> bytes:
    buffer = StringIO()
    csv_writer = writer(buffer, lineterminator="\n")
    csv_writer.writerows(rows_for(invoice))
    return buffer.getvalue().encode("utf-8")
