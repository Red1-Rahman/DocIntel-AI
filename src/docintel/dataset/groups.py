"""Group invoices into output files: single documents and multi-invoice PDFs."""

import hashlib
import random
from collections.abc import Sequence

from docintel.dataset.models import DocumentGroup, GeneratedInvoice, GroupKind


def stable_byte(key: str) -> int:
    """Stable pseudo-random byte for a key, independent of iteration order."""

    return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % 256


def group_documents(invoices: Sequence[GeneratedInvoice], *, seed: int) -> list[DocumentGroup]:
    """Keep sheets and images single; bundle some consecutive digital invoices.

    The bundling stream is seeded separately from invoice generation, so the same
    seed and a larger ``--n`` keep every earlier file and page assignment.
    """

    rng = random.Random(seed)
    groups: list[DocumentGroup] = []
    index = 0
    while index < len(invoices):
        invoice = invoices[index]
        if invoice.gold.source == "digital" and rng.random() < 0.10:
            batch, next_index = _bundle_start(invoices, index, rng)
            if len(batch) > 1:
                groups.append(_bundle(batch))
                index = next_index
                continue
        groups.append(_single(invoice))
        index += 1
    return groups


def _bundle_start(
    invoices: Sequence[GeneratedInvoice], start: int, rng: random.Random
) -> tuple[list[GeneratedInvoice], int]:
    batch = [invoices[start]]
    index = start + 1
    while (
        len(batch) < 3
        and index < len(invoices)
        and invoices[index].gold.source == "digital"
        and rng.random() < 0.5
    ):
        batch.append(invoices[index])
        index += 1
    return batch, index


def _bundle(batch: Sequence[GeneratedInvoice]) -> DocumentGroup:
    name = f"{batch[0].gold.doc_id}.pdf"
    return DocumentGroup(
        file=name, kind="digital_pdf", invoices=[_with_file(i, name) for i in batch]
    )


def _single(invoice: GeneratedInvoice) -> DocumentGroup:
    source = invoice.gold.source
    if source == "digital":
        return _group(invoice, "digital_pdf", ".pdf")
    if source == "scanned":
        return _group(invoice, "scanned_pdf", ".pdf")
    if source == "image":
        return _group(invoice, "image", ".jpg" if invoice.gold.quality_tier == "poor" else ".png")
    extension = ".xlsx" if stable_byte(invoice.gold.doc_id) % 2 == 0 else ".csv"
    return _group(invoice, "sheet", extension)


def _group(invoice: GeneratedInvoice, kind: GroupKind, extension: str) -> DocumentGroup:
    name = f"{invoice.gold.doc_id}{extension}"
    return DocumentGroup(file=name, kind=kind, invoices=[_with_file(invoice, name)])


def _with_file(invoice: GeneratedInvoice, name: str) -> GeneratedInvoice:
    gold = invoice.gold.model_copy(update={"file": name})
    return invoice.model_copy(update={"gold": gold})
