"""Demand control calculation for Faikout.

Pure logic without Home Assistant imports, ported from the ioBroker adapter
(iobroker/src/main.ts: _runDemandControlCore, _checkGuard, _scheduleDemand,
_interpolateCurve).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

DEFAULT_AUTOR = 0.3
GUARD_OFFSET = 0.1
# The firmware offers demand only in 5 % steps from 30 to 100 (HA select,
# web slider); values in between are not taken over by the unit.
DEMAND_STEP = 5
DEMAND_MIN = 30
DEMAND_MAX = 100


def to_demand_step(value: float, low: float = DEMAND_MIN, high: float = DEMAND_MAX) -> int:
    """Round to the nearest 5 % step that lies within [low, high]."""
    step = DEMAND_STEP
    lowest = max(DEMAND_MIN, -(-int(low) // step) * step)  # low rounded up
    highest = min(DEMAND_MAX, int(high) // step * step)  # high rounded down
    nearest = int(value / step + 0.5) * step  # half up, not banker's rounding
    return max(lowest, min(highest, nearest))


@dataclass(slots=True)
class DemandConfig:
    """Settings of the demand control for one device."""

    curve: list[tuple[float, float]] = field(
        default_factory=lambda: [(-5, 80), (0, 75), (5, 65), (10, 55), (15, 30)]
    )
    min_demand: float = 30
    max_demand: float = 95
    boost_enabled: bool = True
    boost_stages: list[tuple[float, float]] = field(
        default_factory=lambda: [(0.3, 5), (0.6, 10)]
    )
    taper_enabled: bool = True
    taper_max: float = 15
    guard_enabled: bool = True
    heatback_normal: float = 3
    heatback_guard: float = 6
    delay_increase: float = 300
    delay_reduce: float = 0


@dataclass(slots=True)
class DemandResult:
    """Result of one demand calculation."""

    base: float
    boost: float
    boost_stage: float | None
    taper: float
    group_floor: float | None
    demand: int
    raw: float = 0.0  # before rounding to 5 % steps (for charts)


def interpolate_curve(curve: list[tuple[float, float]], x: float) -> float:
    """Linear interpolation on the heating curve, clamped at both ends."""
    points = sorted(curve)
    if x <= points[0][0]:
        return points[0][1]
    if x >= points[-1][0]:
        return points[-1][1]
    for (t0, d0), (t1, d1) in zip(points, points[1:]):
        if t0 <= x <= t1:
            return d0 + (x - t0) / (t1 - t0) * (d1 - d0)
    return 0.0


def guard_threshold(autot: float, autor: float | None) -> float:
    """Room temperature from which the guard (and the end of taper) applies."""
    # Rounded: 21 + 0.3 + 0.1 is 21.400000000000002 in floating point, which
    # would keep the guard off at exactly 21.4 °C (bug in the ioBroker original).
    return round(autot + (DEFAULT_AUTOR if autor is None else autor) + GUARD_OFFSET, 3)


def calculate_demand(
    cfg: DemandConfig,
    outdoor: float,
    room: float,
    autot: float | None,
    autor: float | None,
    peer_min_demands: Iterable[float] = (),
) -> DemandResult:
    """Calculate the target demand (outdoor unit power limit in %)."""
    if len(cfg.curve) < 2:
        raise ValueError("demand curve needs at least 2 points")

    base = interpolate_curve(cfg.curve, outdoor)
    demand = base

    boost = 0.0
    boost_stage: float | None = None
    if cfg.boost_enabled and autot is not None:
        diff = autot - room
        for deviation, stage_boost in sorted(cfg.boost_stages, reverse=True):
            if diff >= deviation:
                boost = stage_boost
                boost_stage = deviation
                demand = min(cfg.max_demand, demand + boost)
                break

    taper = 0.0
    if cfg.taper_enabled and autot is not None:
        threshold = guard_threshold(autot, autor)
        if autot < room < threshold:
            taper = (room - autot) / (threshold - autot) * cfg.taper_max
            demand = max(cfg.min_demand, demand - taper)

    demand = max(cfg.min_demand, min(cfg.max_demand, demand))
    result = to_demand_step(demand, cfg.min_demand, cfg.max_demand)

    # Multi-split: never go below the highest minimum demand in the group.
    group_floor: float | None = None
    peers = list(peer_min_demands)
    if peers:
        group_floor = max(peers)
        result = max(result, to_demand_step(group_floor, group_floor))
        demand = max(demand, group_floor)

    return DemandResult(
        base=base,
        boost=boost,
        boost_stage=boost_stage,
        taper=taper,
        group_floor=group_floor,
        demand=result,
        raw=demand,
    )


def guard_transition(
    guard_active: bool, room: float, autot: float | None, autor: float | None
) -> bool | None:
    """Return the new guard state if it changes, otherwise None."""
    if autot is None:
        return None
    if not guard_active and room >= guard_threshold(autot, autor):
        return True
    if guard_active and room <= autot:
        return False
    return None


class DemandRateLimiter:
    """Hold each change (up or down) for its delay since the last change."""

    def __init__(self) -> None:
        self.last_sent: int | None = None
        self.last_change: float = 0.0

    def remaining(self, cfg: DemandConfig, target: int, now: float) -> float:
        """Seconds until target may be sent; 0 means send now, -1 means no change."""
        if self.last_sent is None:
            return 0.0
        if target == self.last_sent:
            return -1.0
        delay = cfg.delay_increase if target > self.last_sent else cfg.delay_reduce
        elapsed = now - self.last_change
        if delay <= 0 or elapsed >= delay:
            return 0.0
        return delay - elapsed

    def release(self) -> None:
        """Let the next change through without delay."""
        self.last_change = float("-inf")

    def mark_sent(self, value: int, now: float) -> None:
        """Record that value was sent at time now."""
        self.last_sent = value
        self.last_change = now


def parse_pairs(text: str) -> list[tuple[float, float]]:
    """Parse '-5:80, 0:75; 5:65' into [(-5, 80), (0, 75), (5, 65)]."""
    pairs: list[tuple[float, float]] = []
    for chunk in text.replace(";", ",").replace("\n", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        left, sep, right = chunk.partition(":")
        if not sep:
            raise ValueError(f"missing ':' in '{chunk}'")
        pairs.append((float(left.strip()), float(right.strip())))
    return pairs


def format_pairs(pairs: Iterable[tuple[float, float]]) -> str:
    """Inverse of parse_pairs."""

    def num(v: float) -> str:
        return str(int(v)) if float(v).is_integer() else str(v)

    return ", ".join(f"{num(a)}:{num(b)}" for a, b in pairs)
