from datetime import date

from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docintel.core.errors import DuplicateInvoiceError
from docintel.db.models import Invoice, normalize_number, normalize_supplier


async def create_invoice(session: AsyncSession, invoice: Invoice) -> Invoice:
    invoice.supplier_norm = normalize_supplier(invoice.supplier)
    invoice.number_norm = normalize_number(invoice.number)
    if inspect(invoice).pending:
        session.expunge(invoice)
    try:
        async with session.begin_nested():
            session.add(invoice)
            await session.flush()
    except IntegrityError as exc:
        diagnostic = getattr(exc.orig, "diag", None)
        constraint_name = getattr(diagnostic, "constraint_name", None)
        if constraint_name is None:
            constraint_name = getattr(exc.orig, "constraint_name", None)
        if constraint_name == "uq_invoice_supplier_number" or (
            constraint_name is None and "uq_invoice_supplier_number" in str(exc.orig)
        ):
            raise DuplicateInvoiceError("Invoice number already exists for this supplier") from exc
        raise
    return invoice


async def list_invoices(
    session: AsyncSession,
    *,
    status: str | None = None,
    supplier_norm: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Invoice]:
    statement = select(Invoice)
    if status is not None:
        statement = statement.where(Invoice.status == status)
    if supplier_norm is not None:
        statement = statement.where(Invoice.supplier_norm == supplier_norm)
    if date_from is not None:
        statement = statement.where(Invoice.invoice_date >= date_from)
    if date_to is not None:
        statement = statement.where(Invoice.invoice_date <= date_to)
    statement = statement.order_by(Invoice.invoice_date.desc().nullslast(), Invoice.id)
    statement = statement.limit(min(max(limit, 1), 100)).offset(max(offset, 0))
    result = await session.scalars(statement)
    return list(result)
