"""SVG charts of the demand control, drawn with the real control function.

Every line is sampled from calculate_demand(), so the chart shows exactly what
the control sends (including 5 % rounding, limits and the multi-split floor).
Pure Python, no Home Assistant imports.

Panel 1: demand over outdoor temperature (curve and one line per boost stage).
Panel 2: actual vs. setpoint: boost steps left of the setpoint, linear taper
         up to the guard threshold, guard zone (unit pauses, no line) and the
         guard hysteresis back to the setpoint.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from html import escape

from .demand import DEFAULT_AUTOR, DemandConfig, calculate_demand, guard_threshold

# Dark surface; series in the fixed categorical order of the reference palette
SURFACE = "#191919"
TEXT = "#efefef"
TEXT_2 = "#9c9c9c"
GRID = "#383838"
SERIES = ["#338ced", "#e76624", "#00a888", "#d28e05"]

WIDTH = 640
PANEL_H = 300
PAD_L, PAD_R, PAD_T, PAD_B = 48, 150, 40, 40
FALLBACK_SETPOINT = 21.0  # the shape of panel 2 does not depend on it
FALLBACK_OUTDOOR = 5.0


@dataclass(slots=True)
class ChartInput:
    """Everything one chart needs."""

    cfg: DemandConfig
    outdoor: float | None = None
    room: float | None = None
    setpoint: float | None = None
    hysteresis: float | None = None
    demand: int | None = None
    peer_min_demands: list[float] = field(default_factory=list)
    guard_active: bool = False


def _de(value: float, digits: int = 1) -> str:
    if abs(value) < 1e-9:
        value = 0.0
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{value:.0f}"
    return text.replace(".", ",").replace("-", "−")


class _Panel:
    """Maps data coordinates into one panel and collects SVG elements."""

    def __init__(self, top: float, x: tuple[float, float], y: tuple[float, float]) -> None:
        self.top = top
        self.x0, self.x1 = x
        self.y0, self.y1 = y
        self.left = PAD_L
        self.right = WIDTH - PAD_R
        self.plot_top = top + PAD_T
        self.bottom = top + PANEL_H - PAD_B
        self.parts: list[str] = []

    def px(self, x: float) -> float:
        return self.left + (x - self.x0) / (self.x1 - self.x0) * (self.right - self.left)

    def py(self, y: float) -> float:
        return self.bottom - (y - self.y0) / (self.y1 - self.y0) * (self.bottom - self.plot_top)

    def text(self, x: float, y: float, s: str, *, color: str = TEXT_2, size: int = 11,
             anchor: str = "start", weight: str = "normal") -> None:
        self.parts.append(
            f'<text x="{x:.1f}" y="{y:.1f}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(s)}</text>'
        )

    def axes(self, title: str, x_ticks: Sequence[float], y_ticks: Sequence[float],
             x_fmt: Callable[[float], str], x_label: str) -> None:
        self.text(self.left, self.top + 22, title, color=TEXT, size=14, weight="600")
        for y in y_ticks:
            py = self.py(y)
            self.parts.append(
                f'<line x1="{self.left}" x2="{self.right}" y1="{py:.1f}" y2="{py:.1f}" '
                f'stroke="{GRID}" stroke-width="1"/>'
            )
            self.text(self.left - 6, py + 4, f"{y:.0f} %", anchor="end")
        for x in x_ticks:
            px = self.px(x)
            self.parts.append(
                f'<line x1="{px:.1f}" x2="{px:.1f}" y1="{self.bottom}" y2="{self.bottom + 4}" '
                f'stroke="{TEXT_2}" stroke-width="1"/>'
            )
            self.text(px, self.bottom + 16, x_fmt(x), anchor="middle")
        self.parts.append(
            f'<line x1="{self.left}" x2="{self.right}" y1="{self.bottom}" y2="{self.bottom}" '
            f'stroke="{TEXT_2}" stroke-width="1"/>'
        )
        self.text(self.right, self.bottom + 32, x_label, anchor="end")

    def hline(self, y: float, label: str) -> None:
        py = self.py(y)
        self.parts.append(
            f'<line x1="{self.left}" x2="{self.right}" y1="{py:.1f}" y2="{py:.1f}" '
            f'stroke="{TEXT_2}" stroke-width="1" stroke-dasharray="4 4"/>'
        )
        self.text(self.left + 4, py - 4, label)

    def vline(self, x: float, label: str, sub: str = "") -> None:
        px = self.px(x)
        self.parts.append(
            f'<line x1="{px:.1f}" x2="{px:.1f}" y1="{self.plot_top}" y2="{self.bottom}" '
            f'stroke="{TEXT_2}" stroke-width="1" stroke-dasharray="4 4"/>'
        )
        self.text(px + 4, self.plot_top + 10, label)
        if sub:
            self.text(px + 4, self.plot_top + 24, sub)

    def series(self, points: list[tuple[float, float]], color: str) -> None:
        path = " ".join(
            f"{'M' if i == 0 else 'L'}{self.px(x):.1f},{self.py(y):.1f}"
            for i, (x, y) in enumerate(points)
        )
        self.parts.append(
            f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2" '
            f'stroke-linejoin="round" stroke-linecap="round"/>'
        )

    def point(self, x: float, y: float, label: str) -> None:
        px, py = self.px(x), self.py(y)
        self.parts.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="6" fill="{TEXT}" '
            f'stroke="{SURFACE}" stroke-width="2"/>'
        )
        anchor = "end" if px > (self.left + self.right) / 2 else "start"
        dx = -10 if anchor == "end" else 10
        self.text(px + dx, py - 10, label, color=TEXT, size=12, anchor=anchor, weight="600")


def _legend(panel: _Panel, entries: list[tuple[str, str, float]]) -> None:
    """Direct labels at the right end of each line, nudged apart."""
    placed: list[float] = []
    for label, color, y in sorted(entries, key=lambda e: -e[2]):
        py = panel.py(y)
        for other in placed:
            if abs(py - other) < 14:
                py = other + 14
        placed.append(py)
        panel.parts.append(
            f'<line x1="{panel.right + 6}" x2="{panel.right + 18}" y1="{py:.1f}" y2="{py:.1f}" '
            f'stroke="{color}" stroke-width="2"/>'
        )
        panel.text(panel.right + 22, py + 4, label, color=TEXT)


def _ticks(lo: float, hi: float, step: float) -> list[float]:
    first = -(-lo // step) * step
    out, x = [], first
    while x <= hi + 1e-9:
        out.append(round(x, 6))
        x += step
    return out


def _sample(lo: float, hi: float, n: int) -> list[float]:
    return [lo + (hi - lo) * i / n for i in range(n + 1)]


def render_svg(inp: ChartInput) -> str:
    """Both panels as one SVG document."""
    cfg = inp.cfg
    setpoint = inp.setpoint if inp.setpoint is not None else FALLBACK_SETPOINT
    hysteresis = inp.hysteresis if inp.hysteresis is not None else DEFAULT_AUTOR
    peers = inp.peer_min_demands

    def result_at(outdoor: float, deviation: float):
        return calculate_demand(cfg, outdoor, setpoint + deviation, setpoint, hysteresis, peers)

    y_ticks = _ticks(0, 100, 20)

    # ---- panel 1: demand over outdoor temperature (calculated, before 5 % rounding)
    temps = [t for t, _ in cfg.curve]
    if inp.outdoor is not None:
        temps.append(inp.outdoor)
    x_lo, x_hi = min(temps) - 5, max(temps) + 5
    p1 = _Panel(0, (x_lo, x_hi), (0, 100))
    p1.axes("Bedarf über Außentemperatur", y_ticks=y_ticks,
            x_ticks=_ticks(x_lo, x_hi, 5), x_fmt=lambda x: f"{_de(x, 0)} °C",
            x_label="Außentemperatur · gesendet wird auf 5 % gerundet")
    p1.hline(cfg.max_demand, f"max {_de(cfg.max_demand, 0)} %")
    p1.hline(cfg.min_demand, f"min {_de(cfg.min_demand, 0)} %")
    xs = _sample(x_lo, x_hi, 240)
    legend: list[tuple[str, str, float]] = []
    lines = [("Heizkurve", 0.0)]
    if cfg.boost_enabled:
        for deviation, boost in sorted(cfg.boost_stages):
            lines.append((f"Boost +{_de(boost, 0)} % (≥{_de(deviation)} K)", deviation))
    for (label, deviation), color in zip(lines, SERIES):
        pts = [(x, result_at(x, -deviation).raw) for x in xs]
        p1.series(pts, color)
        legend.append((label, color, pts[-1][1]))
    _legend(p1, legend)
    if inp.outdoor is not None and inp.demand is not None:
        p1.point(inp.outdoor, inp.demand, f"jetzt {inp.demand} %")

    # ---- panel 2: boost, taper and guard over room temperature minus setpoint
    outdoor = inp.outdoor if inp.outdoor is not None else FALLBACK_OUTDOOR
    guard_at = guard_threshold(setpoint, hysteresis) - setpoint
    guard = cfg.guard_enabled
    deviations = [s for s, _ in cfg.boost_stages] if cfg.boost_enabled else []
    d_lo = -max([0.6, *deviations]) - 0.4
    d_hi = guard_at + (0.6 if guard else 0.4)
    room_dev = inp.room - setpoint if inp.room is not None and inp.setpoint is not None else None
    if room_dev is not None:
        d_lo, d_hi = min(d_lo, room_dev - 0.2), max(d_hi, room_dev + 0.2)
    p2 = _Panel(PANEL_H, (d_lo, d_hi), (0, 100))
    p2.axes("Boost, Taper und Guard: Ist- gegen Sollwert", y_ticks=y_ticks,
            x_ticks=_ticks(d_lo, d_hi, 0.2 if d_hi - d_lo <= 3 else 0.5),
            x_fmt=lambda x: f"{'+' if x > 1e-9 else ''}{_de(x)}",
            x_label=f"Raumtemperatur − Sollwert (K) · Werte bei {_de(outdoor)} °C außen")

    # Where the guard is on, the unit pauses: no demand line there.
    line_end = guard_at if guard else d_hi
    if guard:
        gx = p2.px(guard_at)
        p2.parts.append(
            f'<rect x="{gx:.1f}" y="{p2.plot_top}" width="{p2.right - gx:.1f}" '
            f'height="{p2.bottom - p2.plot_top}" fill="{TEXT_2}" fill-opacity="0.12"/>'
        )
        mid = (gx + p2.right) / 2
        for i, line in enumerate(("Guard an:", "Gerät pausiert",
                                  f"heatback {_de(cfg.heatback_guard)}")):
            p2.text(mid, p2.py(24) + i * 15, line, anchor="middle",
                    color=TEXT if i == 0 else TEXT_2)
        # Hysteresis: once on, the guard stays on until the room is back at the setpoint
        y = p2.py(14)
        x0, x1 = p2.px(0), gx
        p2.parts.append(
            f'<path d="M{x0:.1f},{y - 4:.1f} V{y + 4:.1f} M{x0:.1f},{y:.1f} H{x1:.1f} '
            f'M{x1:.1f},{y - 4:.1f} V{y + 4:.1f}" stroke="{TEXT_2}" stroke-width="1" fill="none"/>'
        )
        p2.text((x0 + x1) / 2, y - 6, "Hysterese", anchor="middle")
        p2.vline(0, "Sollwert", "= Guard aus")
        p2.vline(guard_at, "Guard an", f"ab +{_de(guard_at)} K")
    else:
        p2.vline(0, "Sollwert")

    ds = [d for d in _sample(d_lo, d_hi, 300) if d < line_end] + ([line_end] if guard else [])
    calc = [(d, result_at(outdoor, min(d, line_end - 1e-6)).raw) for d in ds]
    sent = [(d, result_at(outdoor, min(d, line_end - 1e-6)).demand) for d in ds]
    p2.parts.append(
        '<path d="' + " ".join(
            f"{'M' if i == 0 else 'L'}{p2.px(x):.1f},{p2.py(y):.1f}" for i, (x, y) in enumerate(sent)
        ) + f'" fill="none" stroke="{TEXT_2}" stroke-width="1" stroke-dasharray="3 3"/>'
    )
    p2.series(calc, SERIES[0])

    # Legend and notes in the right margin
    y = p2.plot_top + 10
    for label, color, dash, width in (("Bedarf", SERIES[0], "", 2),
                                      ("gesendet (5er-Stufen)", TEXT_2, ' stroke-dasharray="3 3"', 1)):
        p2.parts.append(
            f'<line x1="{p2.right + 6}" x2="{p2.right + 18}" y1="{y - 4:.1f}" y2="{y - 4:.1f}" '
            f'stroke="{color}" stroke-width="{width}"{dash}/>'
        )
        p2.text(p2.right + 22, y, label, color=TEXT)
        y += 15
    notes = []
    if cfg.boost_enabled:
        notes.append("Boost: Stufen")
    if cfg.taper_enabled:
        notes.append(f"Taper: linear, max −{_de(cfg.taper_max, 0)} %")
    if inp.setpoint is None:
        notes.append("Sollwert unbekannt")
    for note in notes:
        y += 6
        p2.text(p2.right + 6, y, note)
        y += 9
    if room_dev is not None and inp.demand is not None:
        state = "Guard aktiv" if inp.guard_active else f"{inp.demand} %"
        p2.point(room_dev, inp.demand, f"jetzt {'+' if room_dev > 0 else ''}{_de(room_dev)} K · {state}")

    height = 2 * PANEL_H
    body = "\n".join(p1.parts + p2.parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" '
        f'width="{WIDTH}" height="{height}" font-family="sans-serif">\n'
        f'<rect width="100%" height="100%" rx="12" fill="{SURFACE}"/>\n{body}\n</svg>\n'
    )
