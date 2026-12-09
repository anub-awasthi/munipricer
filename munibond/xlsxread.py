"""Minimal streaming reader for .xlsx files.

A trade extract can run to hundreds of thousands of rows and tens of megabytes,
so rows are yielded one at a time rather than loaded into memory, and no
spreadsheet library is required.
"""

from __future__ import annotations

import datetime as dt
import re
import zipfile
from collections.abc import Iterator
from xml.etree import ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
EXCEL_EPOCH = dt.date(1899, 12, 30)
_COL = re.compile(r"[A-Z]+")


def excel_date(value: str | float | None) -> dt.date | None:
    """Convert an Excel serial date to a real date.

    Spreadsheets store dates as days since 1899-12-30. Values that are already
    ISO strings are passed through, which keeps CSV and xlsx inputs
    interchangeable.
    """
    if value is None or value == "":
        return None
    if isinstance(value, str):
        iso = value.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", iso):
            try:
                return dt.date.fromisoformat(iso)
            except ValueError:
                return None
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", iso):
            month, day, year = (int(p) for p in iso.split("/"))
            try:
                return dt.date(year, month, day)
            except ValueError:
                return None
    try:
        serial = float(value)
    except (TypeError, ValueError):
        return None
    if not (1 <= serial <= 2_958_465):  # 1900 to 9999
        return None
    return EXCEL_EPOCH + dt.timedelta(days=int(serial))


def _shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    out: list[str] = []
    with z.open("xl/sharedStrings.xml") as fh:
        for _event, el in ET.iterparse(fh, events=("end",)):
            if el.tag == NS + "si":
                out.append("".join(t.text or "" for t in el.iter(NS + "t")))
                el.clear()
    return out


def _sheet_name(z: zipfile.ZipFile, index: int) -> str:
    candidate = f"xl/worksheets/sheet{index}.xml"
    if candidate in z.namelist():
        return candidate
    sheets = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))
    if not sheets:
        raise ValueError("no worksheets in workbook")
    return sheets[min(index - 1, len(sheets) - 1)]


def iter_rows(path: str, sheet: int = 1) -> Iterator[dict[str, str]]:
    """Yield each row as {column letter: cell text}, skipping blank rows."""
    with zipfile.ZipFile(path) as z:
        strings = _shared_strings(z)
        with z.open(_sheet_name(z, sheet)) as fh:
            for _event, el in ET.iterparse(fh, events=("end",)):
                if el.tag != NS + "row":
                    continue
                row: dict[str, str] = {}
                for c in el.findall(NS + "c"):
                    ref = c.get("r") or ""
                    match = _COL.match(ref)
                    if not match:
                        continue
                    kind = c.get("t")
                    v = c.find(NS + "v")
                    inline = c.find(NS + "is")
                    if kind == "s" and v is not None and v.text is not None:
                        try:
                            value = strings[int(v.text)]
                        except (ValueError, IndexError):
                            value = ""
                    elif inline is not None:
                        value = "".join(t.text or "" for t in inline.iter(NS + "t"))
                    elif v is not None:
                        value = v.text or ""
                    else:
                        value = ""
                    if value != "":
                        row[match.group(0)] = value
                el.clear()
                if row:
                    yield row


def iter_records(path: str, sheet: int = 1) -> Iterator[dict[str, str]]:
    """Yield rows as dicts keyed by the header row's column names."""
    header: dict[str, str] | None = None
    for row in iter_rows(path, sheet):
        if header is None:
            header = {col: text for col, text in row.items()}
            continue
        yield {header.get(col, col): text for col, text in row.items()}
