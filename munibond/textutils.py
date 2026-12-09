"""Text normalisation helpers for official-statement PDFs.

Text extracted from muni official statements is noisy in two specific ways that
break naive regex matching:

1.  Justified text leaves stray spaces *inside* words ("Make Who le Period",
    "U n i t e d A i r l i n e s").
2.  Words are hyphenated across line breaks ("redemp-\\ntion").

Everything here is about making a page's text searchable without destroying the
character offsets we need to quote evidence back to the user.
"""

from __future__ import annotations

import re

_DASHES = {
    "‐": "-",
    "‑": "-",
    "‒": "-",
    "–": "-",
    "—": "-",
    "−": "-",
}
_QUOTES = {
    "‘": "'",
    "’": "'",
    "“": '"',
    "”": '"',
    "′": "'",
}

_HYPHEN_BREAK = re.compile(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])")
_LINE_JOIN = re.compile(r"[ \t]*\n[ \t]*")
_MULTISPACE = re.compile(r" {2,}")


def normalize(text: str) -> str:
    """Collapse a page of PDF text into a single searchable line.

    Unicode dashes and quotes are folded to ASCII, hyphenated line breaks are
    repaired, and all newlines become single spaces.
    """
    for src, dst in _DASHES.items():
        text = text.replace(src, dst)
    for src, dst in _QUOTES.items():
        text = text.replace(src, dst)
    text = text.replace(" ", " ").replace("ﬁ", "fi").replace("ﬂ", "fl")
    text = _HYPHEN_BREAK.sub("", text)
    text = _LINE_JOIN.sub(" ", text)
    return _MULTISPACE.sub(" ", text).strip()


def loose(phrase: str) -> str:
    """Build a regex for *phrase* that tolerates stray whitespace inside words.

    ``loose("make whole")`` matches "make whole", "Make Who le" and
    "m a k e w h o l e". Spaces in the input become "one or more spaces";
    every other character may be followed by an optional space.
    """
    parts = []
    for ch in phrase:
        if ch == " ":
            parts.append(r"\s+")
        elif ch.isalnum():
            parts.append(re.escape(ch) + r"\s*")
        else:
            parts.append(re.escape(ch) + r"\s*")
    # Drop the trailing optional-space so the match does not swallow a space.
    pattern = "".join(parts)
    return pattern.rstrip("\\s*") if pattern.endswith(r"\s*") else pattern


def loose_re(phrase: str, flags: int = re.IGNORECASE) -> re.Pattern[str]:
    return re.compile(loose(phrase), flags)


def squeeze(text: str) -> str:
    """Remove every space, for comparisons that should ignore kerning noise."""
    return re.sub(r"\s+", "", text)


def snippet(text: str, start: int, end: int, width: int = 160) -> str:
    """Return a cleaned-up quote around [start, end) for evidence display."""
    lo = max(0, start - width)
    hi = min(len(text), end + width)
    quote = re.sub(r"\s+", " ", text[lo:hi]).strip()
    if lo > 0:
        quote = "..." + quote
    if hi < len(text):
        quote = quote + "..."
    return quote


_MONEY = re.compile(r"\$?\s*([0-9][0-9,]*(?:\.[0-9]+)?)")


def parse_money(raw: str) -> float | None:
    """Parse "$2,012,880,000" or "1,511,723,255.01" into a float."""
    m = _MONEY.search(raw)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_percent(raw: str) -> float | None:
    """Parse "4.270%" into 0.04270."""
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*%", raw)
    if not m:
        return None
    return float(m.group(1)) / 100.0


def humanize_money(value: float | None) -> str:
    if value is None:
        return "n/a"
    for cutoff, suffix, scale in (
        (1e12, "T", 1e12),
        (1e9, "B", 1e9),
        (1e6, "M", 1e6),
        (1e3, "K", 1e3),
    ):
        if abs(value) >= cutoff:
            return f"${value / scale:,.2f}{suffix}"
    return f"${value:,.0f}"
