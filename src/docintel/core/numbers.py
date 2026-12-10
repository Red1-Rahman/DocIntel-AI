import re
from decimal import Decimal, InvalidOperation

_CURRENCY = re.compile(r"[$€£¥₹]|\b(?:USD|EUR|GBP|JPY|INR)\b", re.IGNORECASE)
_ALLOWED = re.compile(r"^[+-]?[\d.,'\u2019\s]+[+-]?$")


def parse_amount(value: str) -> Decimal:
    """Parse common EU/US invoice amount formats without binary floating point."""
    text = _CURRENCY.sub("", value).strip()
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    if text.endswith("-"):
        negative = not negative
        text = text[:-1].strip()
    if text.startswith("-"):
        negative = not negative
        text = text[1:].strip()
    if not text or not _ALLOWED.fullmatch(text):
        raise ValueError(f"Invalid amount: {value!r}")

    compact = re.sub(r"[\s'\u2019]", "", text)
    if "," in compact and "." in compact:
        decimal_mark = "," if compact.rfind(",") > compact.rfind(".") else "."
        thousands_mark = "." if decimal_mark == "," else ","
        compact = compact.replace(thousands_mark, "").replace(decimal_mark, ".")
    elif "," in compact or "." in compact:
        mark = "," if "," in compact else "."
        if compact.count(mark) > 1:
            parts = compact.split(mark)
            if all(len(part) == 3 for part in parts[1:]):
                compact = "".join(parts)
            else:
                raise ValueError(f"Invalid amount: {value!r}")
        elif len(compact.rsplit(mark, 1)[1]) == 3 and len(compact.split(mark)[0]) <= 3:
            compact = compact.replace(mark, "")
        else:
            compact = compact.replace(mark, ".")
    try:
        amount = Decimal(compact)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid amount: {value!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"Invalid amount: {value!r}")
    return -amount if negative else amount
