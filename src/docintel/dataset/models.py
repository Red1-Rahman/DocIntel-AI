"""Models for the synthetic invoice dataset."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic import Field as PydanticField

from docintel.extraction.schemas import InvoiceExtracted

Currency = Literal["USD", "EUR", "GBP", "BDT"]
NumberStyle = Literal["us", "eu"]
SourceKind = Literal["digital", "scanned", "image", "sheet"]
QualityTier = Literal["clean", "degraded", "poor"]
IssueCode = Literal["total_mismatch", "missing_invoice_number", "duplicate_invoice"]
Split = Literal["dev", "test"]
GroupKind = Literal["digital_pdf", "scanned_pdf", "image", "sheet"]


class LineItemFacts(BaseModel):
    """A line item as generated; money stays Decimal end to end."""

    model_config = ConfigDict(extra="forbid")

    description: str
    quantity: int = PydanticField(ge=1, le=99)
    unit_price: Decimal
    line_total: Decimal


class InvoiceFacts(BaseModel):
    """Ground truth values before number and date formatting."""

    model_config = ConfigDict(extra="forbid")

    invoice_number: str | None
    invoice_date: date
    supplier_name: str
    customer_name: str
    currency: Currency
    tax_rate: Decimal
    items: list[LineItemFacts]
    subtotal: Decimal
    tax: Decimal
    total: Decimal


class RenderedLine(BaseModel):
    """Display strings for one line item."""

    description: str
    quantity: str
    unit_price: str
    line_total: str


class RenderedInvoice(BaseModel):
    """Display strings shared by the renderers and the gold builder.

    Gold evidence must exist verbatim in the rendered document, so both sides read
    these strings instead of formatting money independently.
    """

    doc_id: str
    supplier_name: str
    customer_name: str
    invoice_number: str | None
    invoice_date: str
    currency_code: Currency
    currency_symbol: str
    tax_rate_percent: str
    lines: list[RenderedLine]
    subtotal: str
    tax: str
    total: str
    terms: list[str] = PydanticField(default_factory=list)


class GoldDocument(InvoiceExtracted):
    """Gold JSON: ``InvoiceExtracted`` fields plus dataset metadata.

    ``pages`` are absolute pages inside ``file``; every field's evidence ``page`` is
    relative to the start of the invoice (1 = first page of this invoice).
    """

    doc_id: str
    file: str = ""
    pages: list[int] = PydanticField(default_factory=list)
    source: SourceKind
    quality_tier: QualityTier
    layout: str
    number_style: NumberStyle
    expected_issue_codes: list[IssueCode] = PydanticField(default_factory=list)


class GeneratedInvoice(BaseModel):
    facts: InvoiceFacts
    gold: GoldDocument
    rendered: RenderedInvoice


class DocumentGroup(BaseModel):
    """One output file; bundles hold up to three digital PDF invoices."""

    file: str
    kind: GroupKind
    invoices: list[GeneratedInvoice]


class Splits(BaseModel):
    version: int = 1
    seed: int
    count: int
    dev_percent: int
    dev: list[str]
    test: list[str]
    real: list[str] = PydanticField(default_factory=list)


class DatasetSummary(BaseModel):
    seed: int
    count: int
    files: int
    sources: dict[str, int]
    tiers: dict[str, int]
    splits: dict[str, int]
    issues: dict[str, int]
