from datetime import date
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, field_validator, model_validator
from pydantic import Field as PydanticField


class Field[T](BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: T | None = None
    confidence: float = PydanticField(default=0.0, ge=0, le=1)
    evidence: str | None = None
    page: int | None = PydanticField(default=None, ge=1)

    @model_validator(mode="after")
    def validate_value_evidence(self) -> Self:
        if self.value is not None and not (self.evidence and self.evidence.strip()):
            raise ValueError("Non-null extracted values require source evidence")
        if isinstance(self.value, Decimal) and not self.value.is_finite():
            raise ValueError("Decimal values must be finite")
        return self


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: Field[str]
    quantity: Field[Decimal]
    unit_price: Field[Decimal]
    line_total: Field[Decimal]


class InvoiceExtracted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_number: Field[str]
    invoice_date: Field[date]
    supplier_name: Field[str]
    customer_name: Field[str]
    subtotal: Field[Decimal]
    tax: Field[Decimal]
    total: Field[Decimal]
    currency: Field[str]
    line_items: list[LineItem] = PydanticField(default_factory=list)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, field: Field[str]) -> Field[str]:
        if field.value is not None and (len(field.value) != 3 or not field.value.isalpha()):
            raise ValueError("Currency must be a three-letter ISO code")
        if field.value is not None and field.value != field.value.upper():
            raise ValueError("Currency must use uppercase letters")
        return field
