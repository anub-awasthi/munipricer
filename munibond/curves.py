"""Benchmark yield curves used as the starting point for price prediction.

A municipal bond's yield is quoted as a spread to a benchmark: tax-exempt bonds
to the AAA MMD scale, taxable municipals to the US Treasury curve. The curves
shipped here are month-end snapshots; supply your own with ``--curve`` for a
different pricing date or a live scale.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from bisect import bisect_left

CURVE_FILE = os.path.join(os.path.dirname(__file__), "data", "curves.json")


class Curve:
    """A yield curve interpolated linearly in tenor."""

    def __init__(self, name: str, as_of: dt.date | None, points: dict[float, float],
                 source: str = "") -> None:
        self.name = name
        self.as_of = as_of
        self.source = source
        self.tenors = sorted(points)
        self.yields = [points[t] for t in self.tenors]

    def __call__(self, years: float) -> float:
        return self.at(years)

    def at(self, years: float) -> float:
        """Yield (decimal) at *years*, flat-extrapolated past the ends."""
        if not self.tenors:
            return 0.0
        if years <= self.tenors[0]:
            return self.yields[0]
        if years >= self.tenors[-1]:
            return self.yields[-1]
        i = bisect_left(self.tenors, years)
        x0, x1 = self.tenors[i - 1], self.tenors[i]
        y0, y1 = self.yields[i - 1], self.yields[i]
        if x1 == x0:
            return y0
        return y0 + (y1 - y0) * (years - x0) / (x1 - x0)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "as_of": self.as_of.isoformat() if self.as_of else None,
            "source": self.source,
            "points": {str(t): y for t, y in zip(self.tenors, self.yields)},
        }


class CurveSet:
    """The tax-exempt and taxable curves available for a pricing date."""

    def __init__(self, curves: list[dict]) -> None:
        self._raw = curves

    def pick(self, kind: str, as_of: dt.date | None) -> tuple[Curve, str | None]:
        """Return the curve of *kind* nearest to *as_of*, plus a warning if the
        nearest snapshot is more than 45 days away from the pricing date."""
        candidates = [c for c in self._raw if c["kind"] == kind]
        if not candidates:
            raise KeyError(f"no benchmark curve of kind {kind!r}")

        def parse(c):
            return dt.date.fromisoformat(c["as_of"]) if c.get("as_of") else None

        warning = None
        if as_of is None:
            chosen = candidates[0]
        else:
            dated = [(abs((parse(c) - as_of).days), c) for c in candidates if parse(c)]
            if dated:
                gap, chosen = min(dated, key=lambda t: t[0])
                if gap > 45:
                    chosen_date = parse(chosen)
                    warning = (
                        f"nearest {kind} benchmark curve is {chosen_date} "
                        f"({gap} days from the {as_of} pricing date); supply --curve "
                        f"for a dated scale"
                    )
            else:
                chosen = candidates[0]
        points = {float(k): float(v) for k, v in chosen["points"].items()}
        return (
            Curve(chosen["name"], parse(chosen), points, chosen.get("source", "")),
            warning,
        )


def load_curves(path: str | None = None) -> CurveSet:
    with open(path or CURVE_FILE, encoding="utf-8") as fh:
        raw = json.load(fh)
    return CurveSet(raw["curves"])
