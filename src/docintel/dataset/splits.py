"""Dev/test splits keyed by document id, so a larger run keeps old assignments."""

import hashlib
from collections.abc import Sequence
from pathlib import Path

from docintel.dataset.models import Split, Splits

DEV_PERCENT = 70


def assign_split(doc_id: str) -> Split:
    digest = int(hashlib.sha256(doc_id.encode("utf-8")).hexdigest()[:8], 16)
    return "dev" if digest % 100 < DEV_PERCENT else "test"


def build_splits(doc_ids: Sequence[str], *, seed: int) -> Splits:
    return Splits(
        seed=seed,
        count=len(doc_ids),
        dev_percent=DEV_PERCENT,
        dev=[doc_id for doc_id in doc_ids if assign_split(doc_id) == "dev"],
        test=[doc_id for doc_id in doc_ids if assign_split(doc_id) == "test"],
    )


def write_splits(path: Path, splits: Splits, *, force: bool = False) -> None:
    """Write ``splits.json``; a seed mismatch needs an explicit ``force``."""

    if path.exists() and not force:
        existing = Splits.model_validate_json(path.read_text(encoding="utf-8"))
        if existing.seed != splits.seed:
            raise ValueError(
                f"{path} was frozen with seed {existing.seed}; pass --force to replace it"
            )
    path.write_text(splits.model_dump_json(indent=2) + "\n", encoding="utf-8")
