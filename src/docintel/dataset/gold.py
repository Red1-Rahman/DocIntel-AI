"""Build gold documents from generated facts and their display strings."""

from collections.abc import Sequence
from decimal import Decimal

from docintel.dataset.models import (
    GoldDocument,
    InvoiceFacts,
    IssueCode,
    NumberStyle,
    QualityTier,
    RenderedInvoice,
    SourceKind,
)
from docintel.extraction.schemas import Field, LineItem


def _field[T](value: T | None, evidence: str | None) -> Field[T]:
    return Field[T](
        value=value,
        confidence=1.0 if value is not None else 0.0,
        evidence=evidence,
        page=1,
    )


def _line_items(facts: InvoiceFacts, rendered: RenderedInvoice) -> list[LineItem]:
    return [
        LineItem(
            description=_field(item.description, line.description),
            quantity=_field(Decimal(item.quantity), line.quantity),
            unit_price=_field(item.unit_price, line.unit_price),
            line_total=_field(item.line_total, line.line_total),
        )
        for item, line in zip(facts.items, rendered.lines, strict=True)
    ]


def build_gold(
    facts: InvoiceFacts,
    rendered: RenderedInvoice,
    *,
    source: SourceKind,
    quality_tier: QualityTier,
    layout: str,
    number_style: NumberStyle,
    issue_codes: Sequence[IssueCode] = (),
) -> GoldDocument:
    """Assemble gold JSON; evidence is copied from what the renderer will draw."""

    return GoldDocument(
        doc_id=rendered.doc_id,
        source=source,
        quality_tier=quality_tier,
        layout=layout,
        number_style=number_style,
        expected_issue_codes=list(issue_codes),
        invoice_number=_field(facts.invoice_number, rendered.invoice_number),
        invoice_date=_field(facts.invoice_date, rendered.invoice_date),
        supplier_name=_field(facts.supplier_name, rendered.supplier_name),
        customer_name=_field(facts.customer_name, rendered.customer_name),
        subtotal=_field(facts.subtotal, rendered.subtotal),
        tax=_field(facts.tax, rendered.tax),
        total=_field(facts.total, rendered.total),
        currency=_field(facts.currency, rendered.currency_code),
        line_items=_line_items(facts, rendered),
    )
