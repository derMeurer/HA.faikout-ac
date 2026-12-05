"""SVG charts of the demand control, drawn with the real control function.

Every line is sampled from calculate_demand(), so the chart shows exactly what
the control sends (including 5 % rounding, limits and the multi-split floor).
Pure Python, no Home Assistant imports.

Panel 1: demand over outdoor temperature (curve and one line per boost stage).
Panel 2: demand at the current outdoor temperature over the room deviation
         from the setpoint (boost steps left, taper right, guard threshold).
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


def _de(value: float, digits: int = 1) -> str:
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

    def demand_at(outdoor: float, deviation: float) -> int:
        return calculate_demand(cfg, outdoor, setpoint + deviation, setpoint, hysteresis, peers).demand

    y_ticks = _ticks(0, 100, 20)

    # ---- panel 1: demand over outdoor temperature
    temps = [t for t, _ in cfg.curve]
    if inp.outdoor is not None:
        temps.append(inp.outdoor)
    x_lo, x_hi = min(temps) - 5, max(temps) + 5
    p1 = _Panel(0, (x_lo, x_hi), (0, 100))
    p1.axes("Bedarf über Außentemperatur", y_ticks=y_ticks,
            x_ticks=_ticks(x_lo, x_hi, 5), x_fmt=lambda x: f"{_de(x, 0)} °C",
            x_label="Außentemperatur")
    p1.hline(cfg.max_demand, f"max {_de(cfg.max_demand, 0)} %")
    p1.hline(cfg.min_demand, f"min {_de(cfg.min_demand, 0)} %")
    xs = _sample(x_lo, x_hi, 240)
    legend: list[tuple[str, str, float]] = []
    lines = [("Heizkurve", 0.0)]
    if cfg.boost_enabled:
        for deviation, boost in sorted(cfg.boost_stages):
            lines.append((f"Boost +{_de(boost, 0)} % (≥{_de(deviation)} K)", deviation))
    for (label, deviation), color in zip(lines, SERIES):
        pts = [(x, demand_at(x, -deviation)) for x in xs]
        p1.series(pts, color)
        legend.append((label, color, pts[-1][1]))
    _legend(p1, legend)
    if inp.outdoor is not None and inp.demand is not None:
        p1.point(inp.outdoor, inp.demand, f"jetzt {inp.demand} %")

    # ---- panel 2: demand over room deviation at the current outdoor temperature
    outdoor = inp.outdoor if inp.outdoor is not None else FALLBACK_OUTDOOR
    guard_at = guard_threshold(setpoint, hysteresis) - setpoint
    deviations = [s for s, _ in cfg.boost_stages] if cfg.boost_enabled else []
    d_lo = -max([0.6, *deviations]) - 0.4
    d_hi = guard_at + 0.4
    room_dev = inp.room - setpoint if inp.room is not None and inp.setpoint is not None else None
    if room_dev is not None:
        d_lo, d_hi = min(d_lo, room_dev - 0.2), max(d_hi, room_dev + 0.2)
    ds = _sample(d_lo, d_hi, 300)
    pts = [(d, demand_at(outdoor, d)) for d in ds]
    p2 = _Panel(PANEL_H, (d_lo, d_hi), (0, 100))
    p2.axes(f"Bedarf bei {_de(outdoor)} °C außen über Raumabweichung", y_ticks=y_ticks,
            x_ticks=_ticks(d_lo, d_hi, 0.2 if d_hi - d_lo <= 3 else 0.5),
            x_fmt=lambda x: f"{'+' if x > 0 else ''}{_de(x)}",
            x_label="Raum − Sollwert (K)")
    p2.vline(0, "Sollwert")
    if cfg.guard_enabled:
        p2.vline(
            guard_at,
            f"Guard ab +{_de(guard_at)} K",
            f"heatback {_de(cfg.heatback_normal)} → {_de(cfg.heatback_guard)}",
        )
    p2.series(pts, SERIES[0])
    notes = []
    if cfg.boost_enabled:
        notes.append("links: Boost")
    if cfg.taper_enabled:
        notes.append("rechts: Taper")
    _legend(p2, [("Bedarf", SERIES[0], pts[-1][1])])
    if notes:
        p2.text(p2.right + 6, p2.bottom - 20, ", ".join(notes))
    if inp.setpoint is None:
        p2.text(p2.right + 6, p2.bottom - 4, "Sollwert unbekannt")
    if room_dev is not None and inp.demand is not None:
        p2.point(room_dev, inp.demand, f"jetzt {'+' if room_dev > 0 else ''}{_de(room_dev)} K · {inp.demand} %")

    height = 2 * PANEL_H
    body = "\n".join(p1.parts + p2.parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" '
        f'width="{WIDTH}" height="{height}" font-family="sans-serif">\n'
        f'<rect width="100%" height="100%" rx="12" fill="{SURFACE}"/>\n{body}\n</svg>\n'
    )

