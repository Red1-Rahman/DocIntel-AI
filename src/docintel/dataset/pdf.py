"""Render invoice groups to PDFs with reportlab.

``rl_config.invariant`` pins document timestamps and IDs so the same seed produces
byte-identical PDFs.
"""

from io import BytesIO
from typing import NamedTuple
from xml.sax.saxutils import escape

from reportlab import rl_config
from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from docintel.dataset.models import GeneratedInvoice

rl_config.invariant = 1


class Layout(NamedTuple):
    title: str
    font: str
    accent: Color
    table_style: str
    meta_columns: int
    margin: float


LAYOUTS: dict[str, Layout] = {
    "classic": Layout("INVOICE", "Helvetica", HexColor("#1f3a5f"), "grid", 2, 18),
    "modern": Layout("Invoice", "Helvetica", HexColor("#0f766e"), "zebra", 2, 16),
    "compact": Layout("INVOICE", "Helvetica", HexColor("#374151"), "lines", 2, 14),
    "boxed": Layout("Invoice", "Times-Roman", HexColor("#7f1d1d"), "boxed", 1, 20),
    "letterhead": Layout("INVOICE", "Times-Roman", HexColor("#14532d"), "minimal", 1, 26),
    "tabular": Layout("INVOICE", "Helvetica", HexColor("#111827"), "grid", 1, 18),
}

MUTED = HexColor("#6b7280")
BOLD_FONT = {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold"}
PAGE_SIZE: tuple[float, float] = (A4[0], A4[1])


class PdfRender(NamedTuple):
    data: bytes
    starts: dict[str, int]
    total_pages: int


class _PageMarker(Flowable):  # type: ignore[misc]  # reportlab ships no stubs
    """Records the absolute page where an invoice starts."""

    def __init__(self, doc_id: str, starts: dict[str, int]) -> None:
        super().__init__()
        self.doc_id = doc_id
        self.starts = starts

    def wrap(self, available_width: float, available_height: float) -> tuple[float, float]:
        return 0.0, 0.0

    def draw(self) -> None:
        self.starts[self.doc_id] = self.canv.getPageNumber()


def render_pdf(invoices: list[GeneratedInvoice]) -> PdfRender:
    """Render one or more invoices into a single PDF; later invoices start a page."""

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=PAGE_SIZE,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=20 * mm,
        title="Synthetic invoices",
        author="DocIntel-AI",
        creator="DocIntel-AI",
    )
    starts: dict[str, int] = {}
    story: list[Flowable] = []
    for position, invoice in enumerate(invoices):
        if position:
            story.append(PageBreak())
        story.append(_PageMarker(invoice.gold.doc_id, starts))
        story.extend(_invoice_story(invoice, doc.width))
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return PdfRender(data=buffer.getvalue(), starts=starts, total_pages=doc.page)


def _invoice_story(invoice: GeneratedInvoice, width: float) -> list[Flowable]:
    layout = LAYOUTS[invoice.gold.layout]
    styles = _styles(layout)
    story: list[Flowable] = [
        _header(invoice, layout, styles, width),
        Spacer(1, 6 * mm),
        _meta_table(invoice, layout, styles, width),
        Spacer(1, 5 * mm),
        _items_table(invoice, layout, styles, width),
        Spacer(1, 4 * mm),
        _totals_table(invoice, layout, styles, width),
        Spacer(1, 3 * mm),
        Paragraph(f"All amounts in {invoice.rendered.currency_code}.", styles["small"]),
    ]
    if invoice.rendered.terms:
        story.append(PageBreak())
        story.append(Paragraph("Terms and conditions", styles["meta"]))
        story.extend(Paragraph(term, styles["body"]) for term in invoice.rendered.terms)
    return story


def _styles(layout: Layout) -> dict[str, ParagraphStyle]:
    return {
        "supplier": ParagraphStyle(
            "supplier", fontName=BOLD_FONT[layout.font], fontSize=14, leading=17
        ),
        "title": ParagraphStyle(
            "title",
            fontName=BOLD_FONT[layout.font],
            fontSize=20,
            leading=24,
            alignment=2,
            textColor=layout.accent,
        ),
        "meta": ParagraphStyle(
            "meta",
            fontName=BOLD_FONT[layout.font],
            fontSize=9,
            leading=12,
            textColor=layout.accent,
        ),
        "body": ParagraphStyle("body", fontName=layout.font, fontSize=9, leading=12),
        "small": ParagraphStyle(
            "small", fontName=layout.font, fontSize=8, leading=10, textColor=MUTED
        ),
        "cell": ParagraphStyle("cell", fontName=layout.font, fontSize=9, leading=11),
        "right": ParagraphStyle("right", fontName=layout.font, fontSize=9, leading=11, alignment=2),
        "head": ParagraphStyle(
            "head",
            fontName=BOLD_FONT[layout.font],
            fontSize=9,
            leading=11,
            textColor=layout.accent,
        ),
    }


def _header(
    invoice: GeneratedInvoice, layout: Layout, styles: dict[str, ParagraphStyle], width: float
) -> Table:
    table = Table(
        [
            [
                _p(invoice.rendered.supplier_name, styles["supplier"]),
                Paragraph(layout.title, styles["title"]),
            ]
        ],
        colWidths=[width * 0.6, width * 0.4],
    )
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return table


def _meta_table(
    invoice: GeneratedInvoice, layout: Layout, styles: dict[str, ParagraphStyle], width: float
) -> Table:
    rendered = invoice.rendered
    rows = [
        ("Invoice No.", rendered.invoice_number or "not stated"),
        ("Invoice date", rendered.invoice_date),
        ("Bill to", rendered.customer_name),
        ("Currency", rendered.currency_code),
    ]
    cells: list[list[Paragraph]] = []
    if layout.meta_columns == 2:
        for left, right in zip(rows[::2], rows[1::2], strict=False):
            cells.append(
                [
                    _label(left[0], styles),
                    _p(left[1], styles["body"]),
                    _label(right[0], styles),
                    _p(right[1], styles["body"]),
                ]
            )
        widths = [width * 0.18, width * 0.32, width * 0.18, width * 0.32]
    else:
        cells = [[_label(name, styles), _p(value, styles["body"])] for name, value in rows]
        widths = [width * 0.25, width * 0.75]
    table = Table(cells, colWidths=widths)
    table.setStyle(
        TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)])
    )
    return table


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    """Escape user text so reportlab's mini-HTML cannot swallow ``&`` or ``<``."""

    return Paragraph(escape(text), style)


def _label(text: str, styles: dict[str, ParagraphStyle]) -> Paragraph:
    return Paragraph(f"{text}:", styles["small"])


def _items_table(
    invoice: GeneratedInvoice, layout: Layout, styles: dict[str, ParagraphStyle], width: float
) -> Table:
    rows: list[list[object]] = [
        [
            Paragraph("Description", styles["head"]),
            Paragraph("Qty", styles["head"]),
            Paragraph("Unit price", styles["head"]),
            Paragraph("Line total", styles["head"]),
        ]
    ]
    for line in invoice.rendered.lines:
        rows.append(
            [
                _p(line.description, styles["cell"]),
                _p(line.quantity, styles["right"]),
                _p(line.unit_price, styles["right"]),
                _p(line.line_total, styles["right"]),
            ]
        )
    table = Table(rows, colWidths=[width * 0.52, width * 0.10, width * 0.19, width * 0.19])
    table.setStyle(TableStyle(_table_commands(layout.table_style)))
    return table


def _table_commands(style: str) -> list[tuple[object, ...]]:
    commands: list[tuple[object, ...]] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if style in ("grid", "boxed"):
        commands.append(("GRID", (0, 0), (-1, -1), 0.4, HexColor("#9ca3af")))
    if style in ("lines", "minimal"):
        commands.append(("LINEBELOW", (0, 0), (-1, 0), 0.8, HexColor("#374151")))
        commands.append(("LINEBELOW", (0, 1), (-1, -2), 0.25, HexColor("#d1d5db")))
    if style in ("zebra", "boxed"):
        commands.append(
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [HexColor("#f9fafb"), HexColor("#ffffff")])
        )
    return commands


def _totals_table(
    invoice: GeneratedInvoice, layout: Layout, styles: dict[str, ParagraphStyle], width: float
) -> Table:
    rendered = invoice.rendered
    rows = [
        [Paragraph("Subtotal", styles["body"]), _p(rendered.subtotal, styles["right"])],
        [
            Paragraph(f"Tax {rendered.tax_rate_percent}", styles["body"]),
            _p(rendered.tax, styles["right"]),
        ],
        [Paragraph("Total", styles["meta"]), _p(rendered.total, styles["meta"])],
    ]
    table = Table(rows, colWidths=[width * 0.2, width * 0.2], hAlign="RIGHT")
    table.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 2), (-1, 2), 0.8, layout.accent),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    return table


def _footer(canvas: Canvas, doc: SimpleDocTemplate) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, 12 * mm, "Synthetic invoice - DocIntel-AI dataset")
    canvas.drawRightString(
        PAGE_SIZE[0] - doc.rightMargin, 12 * mm, f"Page {canvas.getPageNumber()}"
    )
    canvas.restoreState()
