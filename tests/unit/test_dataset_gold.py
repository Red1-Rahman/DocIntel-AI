import re
from decimal import Decimal

from docintel.dataset.amounts import quantize_money
from docintel.dataset.generate import SyntheticGenerator, source_for, tier_for
from docintel.dataset.models import GeneratedInvoice, GoldDocument
from docintel.extraction.schemas import InvoiceExtracted


def _invoices(seed: int = 7, count: int = 60) -> list[GeneratedInvoice]:
    return SyntheticGenerator(seed).generate(count)


def test_same_seed_produces_identical_gold() -> None:
    first = [invoice.gold.model_dump(mode="json") for invoice in _invoices()]
    second = [invoice.gold.model_dump(mode="json") for invoice in _invoices()]
    assert first == second


def test_gold_validates_as_invoice_extracted() -> None:
    for invoice in _invoices(count=24):
        gold = invoice.gold
        assert isinstance(gold, GoldDocument)
        subset = {name: getattr(gold, name) for name in InvoiceExtracted.model_fields}
        InvoiceExtracted.model_validate(subset)


def test_evidence_matches_printed_values() -> None:
    for invoice in _invoices(count=24):
        gold = invoice.gold
        if gold.invoice_number.value is None:
            assert gold.invoice_number.evidence is None
        else:
            assert gold.invoice_number.evidence == gold.invoice_number.value
        for field in (gold.supplier_name, gold.total, gold.subtotal, gold.tax):
            assert field.value is not None
            assert field.evidence
        for item in gold.line_items:
            for field in (item.description, item.quantity, item.unit_price, item.line_total):
                assert field.value is not None
                assert field.evidence


def test_arithmetic_is_exact_unless_total_is_flagged() -> None:
    for invoice in _invoices(count=40):
        facts = invoice.facts
        line_sum = sum((item.line_total for item in facts.items), Decimal("0"))
        assert facts.subtotal == quantize_money(line_sum)
        assert facts.tax == quantize_money(facts.subtotal * facts.tax_rate / Decimal("100"))
        expected = facts.subtotal + facts.tax
        if "total_mismatch" in invoice.gold.expected_issue_codes:
            assert facts.total == expected + Decimal("1.00")
        else:
            assert facts.total == expected


def test_missing_and_duplicate_flags_are_consistent() -> None:
    invoices = _invoices(count=120)
    for invoice in invoices:
        codes = invoice.gold.expected_issue_codes
        assert ("missing_invoice_number" in codes) is (invoice.gold.invoice_number.value is None)
    duplicates = [
        invoice for invoice in invoices if "duplicate_invoice" in invoice.gold.expected_issue_codes
    ]
    assert duplicates
    pairs = {duplicate.gold.invoice_number.value for duplicate in duplicates}
    for number in pairs:
        same = [invoice for invoice in duplicates if invoice.gold.invoice_number.value == number]
        assert len(same) == 2
        supplier = same[0].gold.supplier_name.value
        assert same[1].gold.supplier_name.value == supplier


def test_all_sources_tiers_and_layouts_are_used() -> None:
    invoices = _invoices(count=120)
    sources = {invoice.gold.source for invoice in invoices}
    tiers = {invoice.gold.quality_tier for invoice in invoices}
    layouts = {invoice.gold.layout for invoice in invoices}
    assert sources == {"digital", "scanned", "image", "sheet"}
    assert tiers == {"clean", "degraded", "poor"}
    assert len(layouts) == 6
    for invoice in invoices:
        if invoice.gold.source in ("digital", "sheet"):
            assert invoice.gold.quality_tier == "clean"


def test_eu_numbers_use_eu_separators() -> None:
    invoices = _invoices(count=120)
    eu = [invoice for invoice in invoices if invoice.gold.number_style == "eu"]
    assert eu
    for invoice in eu:
        evidence = invoice.gold.total.evidence
        assert evidence is not None
        assert re.fullmatch(r"\d{1,3}(\.\d{3})*,\d{2}", evidence)


def test_source_and_tier_mapping_is_deterministic() -> None:
    assert [source_for(index) for index in range(20)].count("digital") == 12
    assert tier_for("digital", index=0) == "clean"
    assert tier_for("sheet", index=3) == "clean"
    assert tier_for("scanned", index=7) == "poor"
    assert tier_for("scanned", index=1) == "degraded"


def test_terms_make_some_invoices_multi_page() -> None:
    invoices = _invoices(count=40)
    assert any(invoice.rendered.terms for invoice in invoices)
    assert all(
        not invoice.rendered.terms for invoice in invoices if invoice.gold.source != "digital"
    )
