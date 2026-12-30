"""Display helpers shared by the desktop tools and Kit receiver."""
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache

KST = timezone(timedelta(hours=9), "KST")


@lru_cache(maxsize=8192)
def natural_key(text):
    """Compare runs of digits by magnitude without limits on identifier length."""
    def part(value):
        if not value.isascii() or not value.isdecimal():
            return (0, value)
        digits = value.lstrip("0") or "0"
        return (1, len(digits), digits, len(value))

    return tuple(part(p) for p in re.split(r"([0-9]+)", text.casefold()) if p)


def korea_time(value):
    """Use KST for display only. Older timestamps without an offset are UTC."""
    if not value:
        return ""
    try:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(KST).isoformat(sep=" ", timespec="milliseconds")
    except (ValueError, OverflowError, TypeError):
        return ""

@lru_cache(maxsize=256)
def search_words(query):
    """Accept copied browse paths. Keep literal URI and NodeId tokens intact."""
    words = []
    for part in query.casefold().split():
        if re.match(r"^(?:ns=\d+;)?[isgb]=|^[a-z][a-z0-9+.-]*:", part):
            words.append(part)
        else:
            words.extend(p for p in re.split(r"[/›>→\\]+", part) if p)
    return tuple(words)
