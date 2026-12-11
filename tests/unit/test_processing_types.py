"""Unit tests for immutable processing result values."""

from docintel.processing.types import TextBlock, Word


def test_word_and_textblock_freeze_list_bboxes() -> None:
    word = Word("amount", 0.9, [0.0, 1.0, 2.0, 3.0])  # type: ignore[arg-type]
    block = TextBlock("amount", [0.0, 1.0, 2.0, 3.0], 0.9)  # type: ignore[arg-type]

    assert word.bbox == (0.0, 1.0, 2.0, 3.0)
    assert block.bbox == (0.0, 1.0, 2.0, 3.0)
    assert hash(word)
    assert hash(block)


def test_word_and_textblock_preserve_tuple_bboxes() -> None:
    bbox = (0.0, 1.0, 2.0, 3.0)

    assert Word("amount", 0.9, bbox).bbox is bbox
    assert TextBlock("amount", bbox, 0.9).bbox is bbox
