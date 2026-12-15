import csv
import io
import random

import openpyxl
import pymupdf
import pytest

from docintel.dataset.degrade import build_plan, images_to_pdf, rasterize
from docintel.dataset.generate import SyntheticGenerator
from docintel.dataset.groups import group_documents
from docintel.dataset.models import DocumentGroup, GeneratedInvoice
from docintel.dataset.pdf import render_pdf
from docintel.dataset.sheet import render_csv, render_xlsx
from docintel.dataset.splits import assign_split


def _kinds(kind: str, count: int = 60) -> list[GeneratedInvoice]:
    generator = SyntheticGenerator(3)
    invoices = generator.generate(count)
    groups = group_documents(invoices, generator.rng)
    return [invoice for group in groups if group.kind == kind for invoice in group.invoices]


def _group_for(invoice: GeneratedInvoice, count: int = 60) -> DocumentGroup:
    generator = SyntheticGenerator(3)
    groups = group_documents(generator.generate(count), generator.rng)
    for group in groups:
        if any(candidate.gold.doc_id == invoice.gold.doc_id for candidate in group.invoices):
            return group
    raise AssertionError("invoice not grouped")


def _text(pdf_bytes: bytes) -> str:
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        return "".join(
            document.load_page(number).get_text() for number in range(document.page_count)
        )
    finally:
        document.close()


def test_pdf_contains_gold_evidence() -> None:
    invoice = _kinds("digital_pdf")[0]
    result = render_pdf([invoice])
    text = _text(result.data)
    for field in (
        invoice.gold.invoice_number,
        invoice.gold.invoice_date,
        invoice.gold.supplier_name,
        invoice.gold.customer_name,
        invoice.gold.subtotal,
        invoice.gold.tax,
        invoice.gold.total,
        invoice.gold.currency,
    ):
        if field.value is not None:
            assert field.evidence is not None
            assert field.evidence in text
    for item in invoice.gold.line_items:
        assert item.description.evidence in text


def test_bundle_start_pages_are_ordered() -> None:
    generator = SyntheticGenerator(3)
    groups = group_documents(generator.generate(60), generator.rng)
    bundle = next(group for group in groups if len(group.invoices) > 1)
    result = render_pdf(bundle.invoices)
    starts = [result.starts[invoice.gold.doc_id] for invoice in bundle.invoices]
    assert starts == sorted(starts)
    assert starts[0] == 1
    assert result.total_pages >= len(bundle.invoices)


def test_terms_add_a_second_page() -> None:
    invoice = next(candidate for candidate in _kinds("digital_pdf") if candidate.rendered.terms)
    result = render_pdf([invoice])
    assert result.total_pages == 2
    assert "Terms and conditions" in _text(result.data)


def test_pdf_is_byte_stable() -> None:
    invoice = _kinds("digital_pdf")[2]
    assert render_pdf([invoice]).data == render_pdf([invoice]).data


def test_sheet_round_trip() -> None:
    invoice = _kinds("sheet")[0]
    workbook = openpyxl.load_workbook(io.BytesIO(render_xlsx(invoice)))
    sheet = workbook[invoice.gold.doc_id]
    values = [cell for row in sheet.iter_rows(values_only=True) for cell in row]
    assert invoice.rendered.supplier_name in values
    assert invoice.rendered.total in values
    rows = list(csv.reader(io.StringIO(render_csv(invoice).decode("utf-8"))))
    assert [row[0] for row in rows if row][:1] == ["Supplier"]


def test_scanned_pdf_has_no_text_layer() -> None:
    invoice = _kinds("scanned_pdf")[0]
    plan = build_plan(invoice.gold.quality_tier, random.Random(11))
    source = render_pdf([invoice]).data
    images = rasterize(source, plan, random.Random(12))
    scanned = images_to_pdf(images, title=invoice.gold.doc_id)
    assert _text(scanned).strip() == ""
    document = pymupdf.open(stream=scanned, filetype="pdf")
    assert document.page_count == len(images)


def test_plans_get_rougher_with_worse_tiers() -> None:
    clean = build_plan("clean", random.Random(1))
    degraded = build_plan("degraded", random.Random(1))
    poor = build_plan("poor", random.Random(1))
    assert clean.dpi > degraded.dpi > poor.dpi
    assert degraded.rotate != 0
    assert poor.noise > degraded.noise
    assert poor.jpeg_quality is not None and poor.jpeg_quality < (degraded.jpeg_quality or 100)


@pytest.mark.parametrize("doc_id", ["syn-0001", "syn-0002", "syn-0100"])
def test_split_assignment_is_stable(doc_id: str) -> None:
    assert assign_split(doc_id) in {"dev", "test"}
    assert assign_split(doc_id) == assign_split(doc_id)
