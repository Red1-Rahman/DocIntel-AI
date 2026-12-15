import json
from pathlib import Path

import pymupdf
import pytest

from docintel.dataset.cli import build_dataset
from docintel.dataset.models import DatasetSummary, GoldDocument
from docintel.dataset.splits import write_splits


def _gold_files(root: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted((root / "gold").glob("*.json"))}


def test_same_seed_writes_identical_gold(tmp_path: Path) -> None:
    first = build_dataset(seed=5, count=12, out_root=tmp_path / "a")
    second = build_dataset(seed=5, count=12, out_root=tmp_path / "b")
    assert first == second
    assert _gold_files(tmp_path / "a") == _gold_files(tmp_path / "b")
    assert sorted(path.name for path in (tmp_path / "a" / "generated").iterdir()) == sorted(
        path.name for path in (tmp_path / "b" / "generated").iterdir()
    )


def test_gold_files_are_complete_and_linked(tmp_path: Path) -> None:
    summary = build_dataset(seed=5, count=12, out_root=tmp_path)
    assert isinstance(summary, DatasetSummary)
    assert summary.count == 12
    assert sum(summary.sources.values()) == 12
    assert sum(summary.tiers.values()) == 12
    assert sum(summary.splits.values()) == 12
    for path in (tmp_path / "gold").glob("*.json"):
        gold = GoldDocument.model_validate_json(path.read_text(encoding="utf-8"))
        assert gold.doc_id == path.stem
        assert gold.file
        assert (tmp_path / "generated" / gold.file).is_file()
        assert gold.pages
        assert gold.pages == sorted(set(gold.pages))


def test_splits_are_disjoint_and_frozen(tmp_path: Path) -> None:
    build_dataset(seed=5, count=12, out_root=tmp_path)
    splits = json.loads((tmp_path / "splits.json").read_text(encoding="utf-8"))
    assert set(splits["dev"]).isdisjoint(splits["test"])
    assert len(splits["dev"]) + len(splits["test"]) == splits["count"] == 12
    assert splits["real"] == []

    build_dataset(seed=5, count=12, out_root=tmp_path)
    unchanged = json.loads((tmp_path / "splits.json").read_text(encoding="utf-8"))
    assert unchanged == splits

    with pytest.raises(ValueError, match="frozen with seed"):
        build_dataset(seed=6, count=12, out_root=tmp_path)
    build_dataset(seed=6, count=12, out_root=tmp_path, force=True)


def test_larger_run_keeps_earlier_gold(tmp_path: Path) -> None:
    build_dataset(seed=5, count=8, out_root=tmp_path / "small")
    build_dataset(seed=5, count=20, out_root=tmp_path / "big")
    for path in (tmp_path / "small" / "gold").glob("*.json"):
        assert (tmp_path / "big" / "gold" / path.name).read_bytes() == path.read_bytes()


def test_gold_survives_round_trip(tmp_path: Path) -> None:
    build_dataset(seed=5, count=12, out_root=tmp_path)
    for path in (tmp_path / "gold").glob("*.json"):
        first = GoldDocument.model_validate_json(path.read_text(encoding="utf-8"))
        payload = json.dumps(first.model_dump(mode="json"), sort_keys=True)
        second = GoldDocument.model_validate_json(payload)
        assert first == second


def test_digital_gold_evidence_appears_in_page_text(tmp_path: Path) -> None:
    build_dataset(seed=9, count=6, out_root=tmp_path)
    checked = 0
    for path in (tmp_path / "gold").glob("*.json"):
        gold = GoldDocument.model_validate_json(path.read_text(encoding="utf-8"))
        if gold.source != "digital":
            continue
        document = pymupdf.open(tmp_path / "generated" / gold.file)
        try:
            text = "".join(
                document.load_page(number).get_text() for number in range(document.page_count)
            )
        finally:
            document.close()
        for field in (gold.invoice_date, gold.supplier_name, gold.total, gold.currency):
            assert field.evidence is not None
            assert field.evidence in text
        for item in gold.line_items:
            assert item.description.evidence in text
        checked += 1
    assert checked >= 2


def test_write_splits_creates_parent_directory(tmp_path: Path) -> None:
    from docintel.dataset.splits import build_splits

    target = tmp_path / "nested" / "splits.json"
    target.parent.mkdir(parents=True)
    write_splits(target, build_splits(["syn-0001"], seed=1))
    assert target.is_file()
