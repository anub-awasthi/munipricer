"""Inline SVG charts for the trajectories.

Drawn by hand rather than with a plotting library, for the same reason the rest
of the package has no dependencies: the HTML report has to open anywhere, offline,
with no build step. Colours come from CSS variables so a chart follows the
report's light and dark treatments, and every series is labelled directly rather
than through a colour-only legend.
"""

from __future__ import annotations

import html
import math
from dataclasses import dataclass

# Geometry. Wide enough for a hundred quarters without the line turning to mush.
WIDTH = 860
HEIGHT = 300
PAD_LEFT = 58
PAD_RIGHT = 18
PAD_TOP = 22
PAD_BOTTOM = 46


@dataclass
class Series:
    label: str
    values: list[float]
    colour: str = "var(--accent)"
    dashed: bool = False
    width: float = 2.0


def _nice_bounds(lo: float, hi: float, pad: float = 0.08) -> tuple[float, float]:
    if hi - lo < 1e-9:
        return lo - 1.0, hi + 1.0
    span = hi - lo
    return lo - span * pad, hi + span * pad


def _ticks(lo: float, hi: float, count: int = 5) -> list[float]:
    """Round axis values covering [lo, hi], about *count* of them."""
    if hi <= lo:
        return [lo]
    raw = (hi - lo) / max(1, count - 1)
    magnitude = 10.0 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    # Snap the step to 1, 2, 5 or 10 times a power of ten so the labels read well.
    for multiple in (1.0, 2.0, 2.5, 5.0, 10.0):
        step = magnitude * multiple
        if (hi - lo) / step <= count + 1:
            break
    start = math.floor(lo / step) * step
    out: list[float] = []
    value = start
    while value <= hi + step * 0.5 and len(out) < 12:
        if value >= lo - step * 0.001:
            out.append(round(value, 6))
        value += step
    return out or [lo, hi]


def line_chart(
    labels: list[str],
    series: list[Series],
    *,
    title: str = "",
    y_label: str = "",
    x_label: str = "",
    baseline: float | None = None,
    baseline_label: str = "",
    height: int = HEIGHT,
) -> str:
    """Render one or more series over shared x labels as an SVG."""
    if not labels or not series or not any(s.values for s in series):
        return "<p class='empty'>No data to chart.</p>"

    n = len(labels)
    plot_w = WIDTH - PAD_LEFT - PAD_RIGHT
    plot_h = height - PAD_TOP - PAD_BOTTOM

    values = [v for s in series for v in s.values]
    if baseline is not None:
        values.append(baseline)
    lo, hi = _nice_bounds(min(values), max(values))

    def x_at(i: int) -> float:
        return PAD_LEFT + (plot_w * i / max(1, n - 1))

    def y_at(v: float) -> float:
        return PAD_TOP + plot_h - (v - lo) / (hi - lo) * plot_h

    parts: list[str] = [
        f"<svg viewBox='0 0 {WIDTH} {height}' class='chart' role='img' "
        f"aria-label='{html.escape(title or y_label)}' "
        f"xmlns='http://www.w3.org/2000/svg'>"
    ]

    # Horizontal gridlines and y-axis labels.
    tick_values = _ticks(lo, hi)
    for tick in tick_values:
        y = y_at(tick)
        parts.append(
            f"<line x1='{PAD_LEFT}' y1='{y:.1f}' x2='{WIDTH - PAD_RIGHT}' y2='{y:.1f}' "
            f"class='grid'/>"
        )
        parts.append(
            f"<text x='{PAD_LEFT - 8}' y='{y + 4:.1f}' class='ylab'>{_fmt(tick)}</text>"
        )

    # The reference line, e.g. the 100 index level or par.
    if baseline is not None:
        y = y_at(baseline)
        parts.append(
            f"<line x1='{PAD_LEFT}' y1='{y:.1f}' x2='{WIDTH - PAD_RIGHT}' y2='{y:.1f}' "
            f"class='baseline'/>"
        )
        # Suppress the label when a y-axis tick already prints that value.
        on_a_tick = any(abs(t - baseline) < (hi - lo) * 1e-3 for t in tick_values)
        if baseline_label and not on_a_tick:
            parts.append(
                f"<text x='{PAD_LEFT + 4}' y='{y - 5:.1f}' "
                f"class='baselab' text-anchor='start'>"
                f"{html.escape(baseline_label)}</text>"
            )

    # X labels: roughly eight, always including the first and last.
    step = max(1, n // 8)
    for i in range(0, n, step):
        parts.append(
            f"<text x='{x_at(i):.1f}' y='{height - PAD_BOTTOM + 18:.1f}' "
            f"class='xlab'>{html.escape(labels[i])}</text>"
        )
    last_drawn = (n - 1) // step * step
    if (n - 1) != last_drawn and x_at(n - 1) - x_at(last_drawn) > 62:
        parts.append(
            f"<text x='{x_at(n - 1):.1f}' y='{height - PAD_BOTTOM + 18:.1f}' "
            f"class='xlab'>{html.escape(labels[-1])}</text>"
        )

    # Axes.
    parts.append(
        f"<line x1='{PAD_LEFT}' y1='{PAD_TOP}' x2='{PAD_LEFT}' "
        f"y2='{PAD_TOP + plot_h}' class='axis'/>"
    )
    parts.append(
        f"<line x1='{PAD_LEFT}' y1='{PAD_TOP + plot_h}' x2='{WIDTH - PAD_RIGHT}' "
        f"y2='{PAD_TOP + plot_h}' class='axis'/>"
    )

    # The series themselves, labelled after they are all drawn.
    labelled: list[Series] = []
    for s in series:
        if not s.values:
            continue
        points = " ".join(
            f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in enumerate(s.values[:n])
        )
        dash = " stroke-dasharray='5 4'" if s.dashed else ""
        parts.append(
            f"<polyline points='{points}' fill='none' stroke='{s.colour}' "
            f"stroke-width='{s.width}' stroke-linejoin='round' "
            f"stroke-linecap='round'{dash}/>"
        )
        labelled.append(s)

    # Series labels go in the top-left of the plot, stacked, so they never
    # collide with the axis labels or run off the edge however the line moves.
    for row, s in enumerate(labelled):
        parts.append(
            f"<text x='{PAD_LEFT + 8}' y='{PAD_TOP + 12 + row * 15}' "
            f"class='slab' fill='{s.colour}'>{html.escape(s.label)}</text>"
        )

    if y_label:
        cy = PAD_TOP + plot_h / 2
        parts.append(
            f"<text x='14' y='{cy:.1f}' class='axlab' "
            f"transform='rotate(-90 14 {cy:.1f})'>{html.escape(y_label)}</text>"
        )
    if x_label:
        parts.append(
            f"<text x='{PAD_LEFT + plot_w / 2:.1f}' y='{height - 6}' "
            f"class='axlab'>{html.escape(x_label)}</text>"
        )
    parts.append("</svg>")
    return "".join(parts)


def _fmt(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    if abs(value) >= 10:
        return f"{value:.0f}"
    return f"{value:.1f}"


CHART_CSS = """
.chart{width:100%;height:auto;display:block;margin:.5rem 0 1rem}
.chart .grid{stroke:var(--line);stroke-width:1}
.chart .axis{stroke:var(--muted);stroke-width:1}
.chart .baseline{stroke:var(--muted);stroke-width:1;stroke-dasharray:3 3}
.chart .ylab{fill:var(--muted);font-size:10px;text-anchor:end}
.chart .xlab{fill:var(--muted);font-size:10px;text-anchor:middle}
.chart .axlab{fill:var(--muted);font-size:10px;text-anchor:middle;
  text-transform:uppercase;letter-spacing:.06em}
.chart .baselab{fill:var(--muted);font-size:9px;text-anchor:end}
.chart .slab{font-size:11px;font-weight:600}
"""
