from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class ParsedDate:
    value: date
    ambiguous: bool = False


def parse_date(value: str) -> ParsedDate:
    """Parse ISO and slash dates; ambiguous day/month order is DD/MM/YYYY."""
    text = value.strip()
    try:
        return ParsedDate(date.fromisoformat(text))
    except ValueError:
        pass
    parts = text.split("/")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError(f"Invalid date: {value!r}")
    first, second, year = (int(part) for part in parts)
    ambiguous = first <= 12 and second <= 12
    if first > 12 and second > 12:
        raise ValueError(f"Invalid date: {value!r}")
    day, month = (second, first) if first <= 12 < second else (first, second)
    try:
        return ParsedDate(date(year, month, day), ambiguous)
    except ValueError as exc:
        raise ValueError(f"Invalid date: {value!r}") from exc
