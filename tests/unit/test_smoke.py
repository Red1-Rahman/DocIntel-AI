"""Smoke test: the package imports and reports its version."""

import docintel


def test_package_imports() -> None:
    assert docintel.__version__ == "0.1.0"
