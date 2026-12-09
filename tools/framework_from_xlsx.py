#!/usr/bin/env python3
"""Rebuild a framework JSON file from a "Predictive Data Points" spreadsheet.

The shipped framework was transcribed from
``O_Hare_2018_OS_Predictive_Data_Points.xlsx``. Use this to regenerate the
descriptive half of the framework after editing that spreadsheet, or to start a
framework from a new one. Scoring rules are not stored in the spreadsheet, so
they are carried over from the existing framework by indicator id and left
empty (``type: none``) for any new row.

    python tools/framework_from_xlsx.py INPUT.xlsx -o munibond/data/framework.json

Reads the .xlsx directly from its XML, so no spreadsheet library is required.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

# Column letter -> framework field, for the Predictive Data Points tab.
COLUMNS = {
    "A": "n",
    "B": "category",
    "C": "name",
    "D": "value_in_source",
    "E": "applies_to",
    "F": "os_hint",
    "G": "price_rationale",
    "H": "volume_rationale",
    "I": "hypothesis",
    "J": "feature",
    "K": "framework_link",
}


def shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    return [
        "".join(t.text or "" for t in si.iter(NS + "t")) for si in root.findall(NS + "si")
    ]


def sheet_rows(z: zipfile.ZipFile, index: int, strings: list[str]):
    root = ET.fromstring(z.read(f"xl/worksheets/sheet{index}.xml"))
    for row in root.iter(NS + "row"):
        cells: dict[str, str] = {}
        for c in row.findall(NS + "c"):
            ref = c.get("r") or ""
            col = re.match(r"[A-Z]+", ref)
            if not col:
                continue
            kind = c.get("t")
            v = c.find(NS + "v")
            inline = c.find(NS + "is")
            if kind == "s" and v is not None:
                value = strings[int(v.text)]
            elif inline is not None:
                value = "".join(t.text or "" for t in inline.iter(NS + "t"))
            elif v is not None:
                value = v.text or ""
            else:
                value = ""
            if value.strip():
                cells[col.group(0)] = value.strip()
        yield cells


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return re.sub(r"_+", "_", slug)[:40] or "indicator"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xlsx", help="the spreadsheet to read")
    ap.add_argument("-o", "--out", required=True, help="framework JSON file to write")
    ap.add_argument("--sheet", type=int, default=1, help="1-based sheet index")
    ap.add_argument(
        "--carry-scoring-from",
        help="existing framework JSON to copy scoring rules from (default: --out if it exists)",
    )
    args = ap.parse_args(argv)

    carry_path = args.carry_scoring_from or (args.out if os.path.exists(args.out) else None)
    carried: dict[str, dict] = {}
    carried_meta: dict = {}
    if carry_path and os.path.exists(carry_path):
        with open(carry_path, encoding="utf-8") as fh:
            carried_meta = json.load(fh)
        carried = {i["id"]: i for i in carried_meta.get("indicators", [])}

    with zipfile.ZipFile(args.xlsx) as z:
        strings = shared_strings(z)
        rows = list(sheet_rows(z, args.sheet, strings))

    # Find the header row, then read every row that starts with a number.
    indicators: list[dict] = []
    for cells in rows:
        n_raw = cells.get("A", "")
        if not re.fullmatch(r"\d+", n_raw):
            continue
        record = {field: cells.get(col, "") for col, field in COLUMNS.items()}
        name = record["name"]
        if not name:
            continue
        ind_id = _match_existing(name, record["category"], carried) or slugify(name)
        existing = carried.get(ind_id, {})
        indicators.append(
            {
                "n": int(n_raw),
                "id": ind_id,
                "category": record["category"],
                "name": existing.get("name") or name,
                "feature": record["feature"],
                "hypothesis": record["hypothesis"],
                "framework_link": record["framework_link"],
                "applies": existing.get("applies", "issue"),
                "sector": existing.get("sector"),
                "os_hint": record["os_hint"] or existing.get("os_hint"),
                "price_rationale": record["price_rationale"],
                "volume_rationale": record["volume_rationale"],
                "source_name": name,
                "price": existing.get("price") or {"type": "none"},
                "volume": existing.get("volume") or {"type": "none"},
                "value_in_source": record["value_in_source"],
            }
        )

    if not indicators:
        print("no indicator rows found; check --sheet", file=sys.stderr)
        return 1

    out = {
        "name": carried_meta.get("name") or os.path.basename(args.xlsx),
        "version": carried_meta.get("version", "1.0.0"),
        "description": carried_meta.get("description", ""),
        "source": os.path.basename(args.xlsx),
        "score_scale": carried_meta.get("score_scale", {
            "min": -2.0, "max": 2.0,
            "meaning": "positive = supportive of a higher price / more trading",
        }),
        "indicators": indicators,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)

    unscored = [i["id"] for i in indicators if i["price"]["type"] == "none"
                and i["volume"]["type"] == "none"]
    print(f"wrote {args.out}: {len(indicators)} indicators")
    if unscored:
        print(f"  {len(unscored)} have no scoring rule yet: {', '.join(unscored)}")
        print("  add a price/volume scoring block for each before they affect the model")
    return 0


def _match_existing(name: str, category: str, carried: dict[str, dict]) -> str | None:
    """Reuse an existing indicator id when the row is clearly the same one.

    Framework names are generalised ("AMT series present") while spreadsheet
    rows name the specific deal ("Series 2018A: AMT"), so each framework entry
    records the spreadsheet wording it came from and that is matched first.
    """
    target = slugify(name)
    for ind_id, item in carried.items():
        if item.get("source_name") and slugify(item["source_name"]) == target:
            return ind_id
    for ind_id, item in carried.items():
        if slugify(item.get("name", "")) == target:
            return ind_id
    for ind_id, item in carried.items():
        if item.get("category") == category and slugify(item.get("name", ""))[:14] == target[:14]:
            return ind_id
    return None


if __name__ == "__main__":
    raise SystemExit(main())
