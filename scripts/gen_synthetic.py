"""Generate the synthetic invoice dataset.

Usage (repo root): ``uv run python scripts/gen_synthetic.py --seed 42 --n 300``
Writes gold JSON to ``eval/datasets/gold/``, frozen splits to
``eval/datasets/splits.json`` and git-ignored files to ``eval/datasets/generated/``.
Same seed => identical output.
"""

from docintel.dataset.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
