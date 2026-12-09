"""Load an official statement PDF into a searchable :class:`Document`."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable

from .models import Document, Page
from .textutils import normalize

PAGE_JOIN = "\n"


def load_pdf(path: str, pages: Iterable[int] | None = None) -> Document:
    """Extract text from *path*.

    ``pages`` optionally restricts extraction to a set of 1-based page numbers,
    which makes repeated runs over a 450-page statement much faster during
    development. Page numbering in the result always reflects the real PDF page.
    """
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise SystemExit(
            "pypdf is required to read PDFs. Install it with: pip install pypdf"
        ) from exc

    if not os.path.exists(path):
        raise FileNotFoundError(path)

    _quiet_pypdf()
    reader = PdfReader(path)
    wanted = set(pages) if pages is not None else None

    page_objs: list[Page] = []
    for idx, page in enumerate(reader.pages, start=1):
        if wanted is not None and idx not in wanted:
            continue
        try:
            raw = page.extract_text() or ""
        except Exception:  # pragma: no cover - malformed page
            raw = ""
        page_objs.append(Page(number=idx, raw=raw, text=normalize(raw)))

    return _assemble(path, page_objs)


def _quiet_pypdf() -> None:
    """Silence pypdf's per-font chatter.

    Official statements embed dozens of subsetted Type 1 fonts, and pypdf logs a
    warning for each one it cannot fully decode. The warnings say nothing about
    whether the text came out usable, and hundreds of them bury the report.
    Set the ``MUNIBOND_PDF_WARNINGS`` environment variable to keep them.
    """
    if os.environ.get("MUNIBOND_PDF_WARNINGS"):
        return
    for name in ("pypdf", "pypdf._cmap", "pypdf._text_extraction", "pypdf.generic"):
        logging.getLogger(name).setLevel(logging.ERROR)


def load_text(path: str, text: str, page_marker: str = "<<<PAGE ") -> Document:
    """Build a Document from pre-extracted text (used by tests and caching).

    The text may contain ``<<<PAGE n>>>`` markers; if it does, pages are split on
    them, otherwise the whole string becomes page 1.
    """
    import re

    if page_marker in text:
        parts = re.split(r"<<<PAGE (\d+)>>>", text)
        page_objs: list[Page] = []
        # parts = [prefix, num, body, num, body, ...]
        for i in range(1, len(parts) - 1, 2):
            number = int(parts[i])
            raw = parts[i + 1]
            page_objs.append(Page(number=number, raw=raw, text=normalize(raw)))
    else:
        page_objs = [Page(number=1, raw=text, text=normalize(text))]
    return _assemble(path, page_objs)


def _assemble(path: str, page_objs: list[Page]) -> Document:
    offsets: list[int] = []
    chunks: list[str] = []
    cursor = 0
    for page in page_objs:
        offsets.append(cursor)
        chunks.append(page.text)
        cursor += len(page.text) + len(PAGE_JOIN)
    full_text = PAGE_JOIN.join(chunks)
    return Document(
        path=path, pages=page_objs, full_text=full_text, page_offsets=offsets
    )


def cache_path_for(pdf_path: str, cache_dir: str) -> str:
    base = os.path.basename(pdf_path)
    stem = os.path.splitext(base)[0]
    return os.path.join(cache_dir, f"{stem}.pages.txt")


def dump_pages(doc: Document, out_path: str) -> None:
    """Write the extracted text out with page markers, for caching/inspection."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        for page in doc.pages:
            fh.write(f"<<<PAGE {page.number}>>>\n")
            fh.write(page.raw)
            fh.write("\n")
