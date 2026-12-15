"""Seeded generation of synthetic invoice facts and their display strings."""

import random
from datetime import date, timedelta
from decimal import Decimal

from faker import Faker

from docintel.dataset.amounts import (
    SYMBOLS,
    format_amount,
    format_date,
    format_percent,
    quantize_money,
)
from docintel.dataset.gold import build_gold
from docintel.dataset.models import (
    Currency,
    GeneratedInvoice,
    InvoiceFacts,
    IssueCode,
    LineItemFacts,
    NumberStyle,
    QualityTier,
    RenderedInvoice,
    RenderedLine,
    SourceKind,
)

BASE_DATE = date(2026, 1, 1)
LAYOUTS: tuple[str, ...] = ("classic", "modern", "compact", "boxed", "letterhead", "tabular")
CURRENCIES: tuple[Currency, ...] = ("USD", "EUR", "GBP", "BDT")
TAX_RATES: tuple[Decimal, ...] = (
    Decimal("0"),
    Decimal("5"),
    Decimal("7.5"),
    Decimal("10"),
    Decimal("20"),
)
NUMBER_PREFIXES: tuple[str, ...] = ("INV", "SINV", "BILL", "REF")
CATALOG: tuple[tuple[str, Decimal], ...] = (
    ("Consulting hours", Decimal("95.00")),
    ("Design retainer", Decimal("480.00")),
    ("On-site support", Decimal("320.00")),
    ("Cloud hosting", Decimal("125.50")),
    ("Licence - annual", Decimal("240.00")),
    ("Hardware adapter", Decimal("39.99")),
    ("Cable set", Decimal("14.75")),
    ("Printer toner", Decimal("68.40")),
    ("Training session", Decimal("550.00")),
    ("Audit report", Decimal("780.00")),
    ("Travel reimbursement", Decimal("92.30")),
    ("Spare battery", Decimal("27.10")),
)
TERMS: tuple[str, ...] = (
    "Payment is due within 30 days of the invoice date.",
    "Late payments may incur a monthly interest charge of 1.5%.",
    "Please quote the invoice number with your bank transfer.",
)


def source_for(index: int) -> SourceKind:
    """Deterministic source mix: 60% digital, 20% scanned, 10% image, 10% sheet."""

    slot = index % 20
    if slot < 12:
        return "digital"
    if slot < 16:
        return "scanned"
    if slot < 18:
        return "image"
    return "sheet"


def tier_for(source: SourceKind, index: int) -> QualityTier:
    if source in ("digital", "sheet"):
        return "clean"
    return "poor" if index % 7 == 0 else "degraded"


def layout_for_shell(source: SourceKind) -> str:
    return "tabular" if source == "sheet" else "classic"


class SyntheticGenerator:
    """Generates invoices from one seed; two runs with the same seed are identical."""

    def __init__(self, seed: int = 42) -> None:
        self.seed = seed
        self.rng = random.Random(seed)
        self.faker = Faker()
        self.faker.seed_instance(seed)
        self._next_doc = 1
        self._next_serial = 1

    def generate(self, count: int) -> list[GeneratedInvoice]:
        invoices: list[GeneratedInvoice] = []
        index = 0
        while len(invoices) < count:
            invoice = self._invoice(index)
            if index % 53 == 0 and invoice.facts.invoice_number is not None:
                pair = [self._flagged(invoice, "duplicate_invoice"), self._duplicate(invoice)]
                invoices.extend(pair[: count - len(invoices)])
            else:
                invoices.append(invoice)
            index += 1
        return invoices

    def _doc_id(self) -> str:
        doc_id = f"syn-{self._next_doc:04d}"
        self._next_doc += 1
        return doc_id

    def _next_number(self, year: int) -> str:
        prefix = self.rng.choice(NUMBER_PREFIXES)
        number = f"{prefix}-{year}-{self._next_serial:05d}"
        self._next_serial += 1
        return number

    def _invoice(self, index: int) -> GeneratedInvoice:
        source = source_for(index)
        currency = self.rng.choice(CURRENCIES)
        style: NumberStyle = "eu" if currency == "EUR" and self.rng.random() < 0.6 else "us"
        layout = self.rng.choice(LAYOUTS) if source != "sheet" else layout_for_shell(source)
        facts, issues = self._facts(index, currency)
        rendered = self._render(
            facts,
            style=style,
            source=source,
            with_terms=source == "digital" and index % 9 == 0,
        )
        gold = build_gold(
            facts,
            rendered,
            source=source,
            quality_tier=tier_for(source, index),
            layout=layout,
            number_style=style,
            issue_codes=issues,
        )
        return GeneratedInvoice(facts=facts, gold=gold, rendered=rendered)

    def _facts(self, index: int, currency: Currency) -> tuple[InvoiceFacts, list[IssueCode]]:
        invoice_date = BASE_DATE + timedelta(days=self.rng.randrange(365))
        missing_number = index % 17 == 0
        number = None if missing_number else self._next_number(invoice_date.year)
        items = self._items()
        tax_rate = self.rng.choice(TAX_RATES)
        subtotal = quantize_money(sum((item.line_total for item in items), Decimal("0")))
        tax = quantize_money(subtotal * tax_rate / Decimal("100"))
        total = subtotal + tax
        issues: list[IssueCode] = []
        if missing_number:
            issues.append("missing_invoice_number")
        if index > 0 and index % 11 == 0:
            total = total + Decimal("1.00")
            issues.append("total_mismatch")
        facts = InvoiceFacts(
            invoice_number=number,
            invoice_date=invoice_date,
            supplier_name=str(self.faker.company()),
            customer_name=str(self.faker.company()),
            currency=currency,
            tax_rate=tax_rate,
            items=items,
            subtotal=subtotal,
            tax=tax,
            total=total,
        )
        return facts, issues

    def _items(self) -> list[LineItemFacts]:
        items: list[LineItemFacts] = []
        for _ in range(self.rng.randint(1, 25)):
            description, base = self.rng.choice(CATALOG)
            factor = Decimal(self.rng.randrange(90, 111)) / Decimal("100")
            unit_price = quantize_money(base * factor)
            quantity = self.rng.randint(1, 9)
            items.append(
                LineItemFacts(
                    description=description,
                    quantity=quantity,
                    unit_price=unit_price,
                    line_total=quantize_money(unit_price * quantity),
                )
            )
        return items

    def _render(
        self,
        facts: InvoiceFacts,
        *,
        style: NumberStyle,
        source: SourceKind,
        with_terms: bool,
    ) -> RenderedInvoice:
        lines = [
            RenderedLine(
                description=item.description,
                quantity=str(item.quantity),
                unit_price=format_amount(item.unit_price, style),
                line_total=format_amount(item.line_total, style),
            )
            for item in facts.items
        ]
        return RenderedInvoice(
            doc_id=self._doc_id(),
            supplier_name=facts.supplier_name,
            customer_name=facts.customer_name,
            invoice_number=facts.invoice_number,
            invoice_date=format_date(facts.invoice_date, style),
            currency_code=facts.currency,
            currency_symbol=SYMBOLS[facts.currency].strip(),
            tax_rate_percent=format_percent(facts.tax_rate),
            lines=lines,
            subtotal=format_amount(facts.subtotal, style),
            tax=format_amount(facts.tax, style),
            total=format_amount(facts.total, style),
            terms=list(TERMS) if with_terms else [],
        )

    @staticmethod
    def _flagged(invoice: GeneratedInvoice, code: IssueCode) -> GeneratedInvoice:
        codes = [*invoice.gold.expected_issue_codes, code]
        gold = invoice.gold.model_copy(update={"expected_issue_codes": codes})
        return invoice.model_copy(update={"gold": gold})

    def _duplicate(self, invoice: GeneratedInvoice) -> GeneratedInvoice:
        duplicate = self._render(
            invoice.facts,
            style=invoice.gold.number_style,
            source=invoice.gold.source,
            with_terms=False,
        )
        gold = build_gold(
            invoice.facts,
            duplicate,
            source=invoice.gold.source,
            quality_tier=invoice.gold.quality_tier,
            layout=invoice.gold.layout,
            number_style=invoice.gold.number_style,
            issue_codes=["duplicate_invoice"],
        )
        return GeneratedInvoice(facts=invoice.facts, gold=gold, rendered=duplicate)
