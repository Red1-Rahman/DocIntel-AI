from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from docintel.api.schemas import ErrorResponse
from docintel.core.errors import ErrorCode
from docintel.extraction.schemas import Field, InvoiceExtracted, LineItem


def test_invoice_json_round_trip_and_json_schema() -> None:
    invoice = InvoiceExtracted(
        invoice_number=Field[str](value="INV-1", evidence="Invoice INV-1"),
        invoice_date=Field[date](value=date(2025, 3, 4), evidence="04/03/2025"),
        supplier_name=Field[str](value="Acme", evidence="Acme"),
        customer_name=Field[str](),
        subtotal=Field[Decimal](value=Decimal("10.00"), evidence="10.00"),
        tax=Field[Decimal](value=Decimal("2.00"), evidence="2.00"),
        total=Field[Decimal](value=Decimal("12.00"), evidence="12.00"),
        currency=Field[str](value="USD", evidence="USD"),
        line_items=[
            LineItem(
                description=Field[str](value="Item", evidence="Item"),
                quantity=Field[Decimal](value=Decimal("1"), evidence="1"),
                unit_price=Field[Decimal](value=Decimal("10.00"), evidence="10.00"),
                line_total=Field[Decimal](value=Decimal("10.00"), evidence="10.00"),
            )
        ],
    )
    decoded = InvoiceExtracted.model_validate_json(invoice.model_dump_json())
    assert decoded == invoice
    assert decoded.total.value == Decimal("12.00")
    assert InvoiceExtracted.model_json_schema()["title"] == "InvoiceExtracted"


def test_error_schema_uses_stable_codes() -> None:
    payload = ErrorResponse(code=ErrorCode.CORRUPT_FILE, message="Cannot read file")
    assert ErrorResponse.model_validate_json(payload.model_dump_json()) == payload


def test_currency_must_be_uppercase_three_letters() -> None:
    with pytest.raises(ValidationError):
        InvoiceExtracted.model_validate(
            {
                "invoice_number": {},
                "invoice_date": {},
                "supplier_name": {},
                "customer_name": {},
                "subtotal": {},
                "tax": {},
                "total": {},
                "currency": {"value": "usd"},
            }
        )


@pytest.mark.parametrize("raw", [Decimal("NaN"), Decimal("Infinity")])
def test_decimal_fields_reject_non_finite_values(raw: Decimal) -> None:
    with pytest.raises(ValidationError):
        Field[Decimal](value=raw, evidence=str(raw))


def test_non_null_fields_require_evidence() -> None:
    with pytest.raises(ValidationError):
        Field[str](value="INV-1")
