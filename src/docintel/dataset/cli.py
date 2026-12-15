"""Build the synthetic dataset: gold JSON, frozen splits and rendered files."""

import argparse
import hashlib
import json
import random
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from docintel.dataset.degrade import build_plan, images_to_pdf, rasterize, save_image
from docintel.dataset.generate import SyntheticGenerator
from docintel.dataset.groups import group_documents
from docintel.dataset.models import DatasetSummary, DocumentGroup, GoldDocument, Splits
from docintel.dataset.pdf import render_pdf
from docintel.dataset.sheet import render_csv, render_xlsx
from docintel.dataset.splits import build_splits, write_splits

DEFAULT_SEED = 42
DEFAULT_COUNT = 300
DEFAULT_OUT = Path("eval/datasets")


def build_dataset(
    *,
    seed: int = DEFAULT_SEED,
    count: int = DEFAULT_COUNT,
    out_root: Path = DEFAULT_OUT,
    force: bool = False,
) -> DatasetSummary:
    """Generate ``count`` invoices; same seed => same gold, splits and PDFs."""

    generator = SyntheticGenerator(seed)
    groups = group_documents(generator.generate(count), generator.rng)
    generated_dir = out_root / "generated"
    gold_dir = out_root / "gold"
    _reset(generated_dir, "syn-*")
    _reset(gold_dir, "syn-*.json")
    gold_docs: list[GoldDocument] = []
    for group in groups:
        pages = _write_group(group, generated_dir, seed=seed)
        for invoice in group.invoices:
            gold = invoice.gold.model_copy(update={"pages": pages[invoice.gold.doc_id]})
            _write_gold(gold_dir, gold)
            gold_docs.append(gold)
    splits = build_splits([doc.doc_id for doc in gold_docs], seed=seed)
    write_splits(out_root / "splits.json", splits, force=force)
    return _summary(seed, len(groups), gold_docs, splits)


def _reset(directory: Path, pattern: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for path in directory.glob(pattern):
        path.unlink()


def _write_group(group: DocumentGroup, directory: Path, *, seed: int) -> dict[str, list[int]]:
    path = directory / group.file
    if group.kind == "digital_pdf":
        result = render_pdf(group.invoices)
        path.write_bytes(result.data)
        return _page_ranges(result.starts, result.total_pages)
    invoice = group.invoices[0]
    if group.kind == "sheet":
        path.write_bytes(render_xlsx(invoice) if path.suffix == ".xlsx" else render_csv(invoice))
        return {invoice.gold.doc_id: [1]}
    rng = random.Random(_file_seed(seed, group.file))
    plan = build_plan(invoice.gold.quality_tier, rng)
    images = rasterize(render_pdf([invoice]).data, plan, rng)
    if group.kind == "scanned_pdf":
        quality = plan.jpeg_quality or 55
        path.write_bytes(images_to_pdf(images, title=invoice.gold.doc_id, quality=quality))
        return {invoice.gold.doc_id: list(range(1, len(images) + 1))}
    save_image(images[0], path, jpeg_quality=plan.jpeg_quality)
    return {invoice.gold.doc_id: [1]}


def _page_ranges(starts: dict[str, int], total_pages: int) -> dict[str, list[int]]:
    ordered = sorted(starts.items(), key=lambda item: item[1])
    ranges: dict[str, list[int]] = {}
    for position, (doc_id, start) in enumerate(ordered):
        end = ordered[position + 1][1] - 1 if position + 1 < len(ordered) else total_pages
        ranges[doc_id] = list(range(start, end + 1))
    return ranges


def _write_gold(directory: Path, gold: GoldDocument) -> None:
    payload = gold.model_dump(mode="json")
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    (directory / f"{gold.doc_id}.json").write_text(text, encoding="utf-8")


def _summary(
    seed: int, files: int, gold_docs: list[GoldDocument], splits: Splits
) -> DatasetSummary:
    return DatasetSummary(
        seed=seed,
        count=len(gold_docs),
        files=files,
        sources=dict(Counter(doc.source for doc in gold_docs)),
        tiers=dict(Counter(doc.quality_tier for doc in gold_docs)),
        splits={"dev": len(splits.dev), "test": len(splits.test)},
        issues=dict(Counter(code for doc in gold_docs for code in doc.expected_issue_codes)),
    )


def _file_seed(seed: int, name: str) -> int:
    return int(hashlib.sha256(f"{seed}:{name}".encode()).hexdigest()[:8], 16)


def _counts(label: str, counts: dict[str, int]) -> str:
    body = " ".join(f"{name}={value}" for name, value in sorted(counts.items()))
    return f"{label:<7}{body}"


def _print_summary(summary: DatasetSummary, out_root: Path) -> None:
    print(f"seed={summary.seed} docs={summary.count} files={summary.files}")
    print(_counts("source", summary.sources))
    print(_counts("tier", summary.tiers))
    print(_counts("split", summary.splits))
    print(_counts("issues", summary.issues))
    print(f"gold -> {out_root / 'gold'}")
    print(f"files -> {out_root / 'generated'}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the synthetic invoice dataset.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="generator seed")
    parser.add_argument("--n", type=int, default=DEFAULT_COUNT, help="number of invoices")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="dataset root")
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace a splits.json that was frozen with another seed",
    )
    args = parser.parse_args(argv)
    summary = build_dataset(seed=args.seed, count=args.n, out_root=args.out, force=args.force)
    _print_summary(summary, args.out)
    return 0
