"""1H structural support and resistance zones for TCP."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping

import numpy as np
import pandas as pd

from agent.strategy.tcp.contract import TcpDirection, TcpParams
from agent.strategy.tcp.helpers import row_atr


@dataclass(frozen=True)
class TcpZone:
    """Scored 1h price zone."""

    zone_id: str
    kind: Literal["support", "resistance"]
    low: float
    high: float
    center: float
    score: float
    pivot_index: int


def _confirmed_pivot_lows(low: np.ndarray, k: int) -> list[tuple[int, float]]:
    pivots: list[tuple[int, float]] = []
    n = len(low)
    for t in range(k, n - k):
        left = low[t - k : t]
        right = low[t + 1 : t + k + 1]
        if low[t] < float(np.min(left)) and low[t] <= float(np.min(right)):
            pivots.append((t, float(low[t])))
    return pivots


def _confirmed_pivot_highs(high: np.ndarray, k: int) -> list[tuple[int, float]]:
    pivots: list[tuple[int, float]] = []
    n = len(high)
    for t in range(k, n - k):
        left = high[t - k : t]
        right = high[t + 1 : t + k + 1]
        if high[t] > float(np.max(left)) and high[t] >= float(np.max(right)):
            pivots.append((t, float(high[t])))
    return pivots


def _zone_width(center: float, atr_1h: float, params: TcpParams) -> float:
    return max(params.zone_width_atr_alpha * atr_1h, params.zone_width_pct_beta * center)


def _count_reactions(
    frame: pd.DataFrame,
    low: float,
    high: float,
    *,
    start_idx: int,
) -> int:
    """Count distinct visits to the zone (grouped touches)."""
    visits = 0
    inside = False
    subset = frame.iloc[start_idx:]
    for _, row in subset.iterrows():
        price_low = float(row["low"])
        price_high = float(row["high"])
        touches = price_low <= high and price_high >= low
        if touches and not inside:
            visits += 1
            inside = True
        elif not touches:
            inside = False
    return visits


def build_zones(
    frame: pd.DataFrame,
    params: TcpParams,
    *,
    max_age_bars: int = 200,
) -> list[TcpZone]:
    """Build confirmed 1h zones from delayed pivots only."""
    if len(frame) < params.pivot_lookback * 2 + 5:
        return []
    work = frame.reset_index(drop=True)
    low = work["low"].astype(float).to_numpy()
    high = work["high"].astype(float).to_numpy()
    atr_row = row_atr(work.iloc[-1])
    zones: list[TcpZone] = []
    start = max(0, len(work) - max_age_bars)
    for idx, price in _confirmed_pivot_lows(low, params.pivot_lookback):
        if idx < start:
            continue
        half = _zone_width(price, atr_row, params)
        z_low = price - half
        z_high = price + half
        reactions = _count_reactions(work, z_low, z_high, start_idx=idx)
        recency = 1.0 - min(1.0, (len(work) - 1 - idx) / max(max_age_bars, 1))
        score = reactions * 2.0 + recency
        zones.append(
            TcpZone(
                zone_id=f"sup-{idx}-{price:.2f}",
                kind="support",
                low=z_low,
                high=z_high,
                center=price,
                score=score,
                pivot_index=idx,
            )
        )
    for idx, price in _confirmed_pivot_highs(high, params.pivot_lookback):
        if idx < start:
            continue
        half = _zone_width(price, atr_row, params)
        z_low = price - half
        z_high = price + half
        reactions = _count_reactions(work, z_low, z_high, start_idx=idx)
        recency = 1.0 - min(1.0, (len(work) - 1 - idx) / max(max_age_bars, 1))
        score = reactions * 2.0 + recency
        zones.append(
            TcpZone(
                zone_id=f"res-{idx}-{price:.2f}",
                kind="resistance",
                low=z_low,
                high=z_high,
                center=price,
                score=score,
                pivot_index=idx,
            )
        )
    zones.sort(key=lambda z: z.score, reverse=True)
    return zones


def chart_level_zones(
    row: Mapping[str, Any] | None,
    timeframe: str,
    params: TcpParams,
) -> list[TcpZone]:
    """Zones from the same support and resistance prices drawn on the chart.

    Pivot zones can lag a level the chart already marks. These zones let a
    candle that has entered that level count as a zone approach.
    """
    if row is None:
        return []
    atr = row_atr(row)
    zones: list[TcpZone] = []
    levels = (("support", "support_price"), ("resistance", "resistance_price"))
    for kind, key in levels:
        try:
            price = float(row.get(key) or 0.0)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            price = 0.0
        if price != price or price <= 0.0:
            continue
        half = _zone_width(price, atr, params)
        zones.append(
            TcpZone(
                zone_id=f"{kind[:3]}-{timeframe}-chart-{price:.2f}",
                kind=kind,  # type: ignore[arg-type]
                low=price - half,
                high=price + half,
                center=price,
                score=float(params.zone_min_reactions) + 1.0,
                pivot_index=-1,
            )
        )
    return zones


_BULL_PATTERN_ZONE = (
    "chp_asc_triangle",
    "chp_bull_flag",
    "chp_double_bottom",
    "chp_sym_triangle",
    "tl_uptrend_detected",
)
_BEAR_PATTERN_ZONE = (
    "chp_desc_triangle",
    "chp_bear_flag",
    "chp_double_top",
    "chp_sym_triangle",
    "tl_downtrend_detected",
)


def _flagged(row: Mapping[str, Any], names: tuple[str, ...]) -> bool:
    for name in names:
        try:
            value = float(row.get(name) or 0.0)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if value > 0.0:
            return True
    return False


def pattern_range_zone(
    frame: pd.DataFrame,
    row: Mapping[str, Any] | None,
    *,
    timeframe: str,
    direction: str,
    params: TcpParams,
    lookback: int = 8,
) -> TcpZone | None:
    """Support or resistance taken from the active chart pattern's recent range.

    Swing support can sit well below a triangle or double bottom that price is
    already testing. The pattern's own recent low or high is that level.
    """
    if row is None or frame.empty or len(frame) < 5:
        return None
    long_setup = direction == TcpDirection.LONG.value
    names = _BULL_PATTERN_ZONE if long_setup else _BEAR_PATTERN_ZONE
    if not _flagged(row, names):
        return None
    window = frame.iloc[-min(len(frame), lookback) :]
    range_low = float(window["low"].min())
    range_high = float(window["high"].max())
    if range_high <= range_low:
        return None
    atr = row_atr(row)
    span = range_high - range_low
    if long_setup:
        center = range_low
        kind: Literal["support", "resistance"] = "support"
        half = max(_zone_width(center, atr, params), span * 0.35)
        z_low = center - _zone_width(center, atr, params)
        z_high = center + half
    else:
        center = range_high
        kind = "resistance"
        half = max(_zone_width(center, atr, params), span * 0.35)
        z_high = center + _zone_width(center, atr, params)
        z_low = center - half
    return TcpZone(
        zone_id=f"{kind[:3]}-{timeframe}-pattern-{center:.2f}",
        kind=kind,
        low=z_low,
        high=z_high,
        center=center,
        score=float(params.zone_min_reactions) + 1.5,
        pivot_index=-1,
    )


def resolve_setup_zone(zones: list[TcpZone], setup: Any) -> TcpZone | None:
    """Return the live zone for a setup, or the bounds saved when it was chosen.

    Pattern zone ids include the latest swing price, so a later bar builds a
    new id. Entry still has to use the support or resistance that was stored.
    """
    zone_id = str(getattr(setup, "zone_id", "") or "")
    if not zone_id:
        return None
    for zone in zones:
        if zone.zone_id == zone_id:
            return zone
    try:
        low = float(getattr(setup, "zone_low", 0.0) or 0.0)
        high = float(getattr(setup, "zone_high", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None
    if low <= 0.0 or high <= low:
        return None
    direction = str(getattr(setup, "direction", "") or "")
    kind: Literal["support", "resistance"] = (
        "support" if direction == TcpDirection.LONG.value else "resistance"
    )
    return TcpZone(
        zone_id=zone_id,
        kind=kind,
        low=low,
        high=high,
        center=(low + high) / 2.0,
        score=float(getattr(setup, "zone_score", 2.0) or 2.0),
        pivot_index=-1,
    )


def hourly_zone_touched(
    zones: list[TcpZone],
    *,
    direction: str,
    low: float,
    high: float,
    close: float,
    atr: float,
    params: TcpParams,
) -> TcpZone | None:
    """1h support or resistance whose band the 15m candle actually reached."""
    kind = "support" if direction == TcpDirection.LONG.value else "resistance"
    hits = [
        zone
        for zone in zones
        if zone.kind == kind
        and "1h" in zone.zone_id
        and bar_reaches_zone(
            low=low,
            high=high,
            close=close,
            zone=zone,
            atr=atr,
            params=params,
        )
    ]
    if not hits:
        return None
    return min(hits, key=lambda zone: abs(close - zone.center))


def price_near_zone(
    price: float,
    zone: TcpZone,
    atr_1h: float,
    params: TcpParams,
) -> bool:
    """True when price is inside or within proximity of the zone."""
    if zone.low <= price <= zone.high:
        return True
    dist = min(abs(price - zone.low), abs(price - zone.high))
    return dist <= params.zone_proximity_atr * atr_1h


def bar_reaches_zone(
    *,
    low: float,
    high: float,
    close: float,
    zone: TcpZone,
    atr: float,
    params: TcpParams,
) -> bool:
    """True when the candle overlaps the zone or trades inside the chart band.

    Chart support and resistance are drawn at half an ATR around the level.
    A 4h level is wider than the 1h ATR used for proximity, so the pad is at
    least the zone's own half-width. That keeps a candle inside the drawn band
    counted as a touch.
    """
    if low <= zone.high and high >= zone.low:
        return True
    half = max(0.0, (zone.high - zone.low) * 0.5)
    pad = max(params.zone_proximity_atr * atr, half)
    band_low = zone.low - pad
    band_high = zone.high + pad
    return any(band_low <= probe <= band_high for probe in (close, low, high))


def select_zone(
    zones: list[TcpZone],
    direction: str,
    price: float,
    atr_1h: float,
    params: TcpParams,
    *,
    bar_low: float | None = None,
    bar_high: float | None = None,
) -> TcpZone | None:
    """Pick the best qualifying zone for the trend direction.

    A close inside the zone qualifies. So does a wick that enters the zone,
    which is how a candle shows up on the chart as tagging support or resistance.
    """
    kind = "support" if direction == TcpDirection.LONG.value else "resistance"
    candidates = [z for z in zones if z.kind == kind and z.score >= params.zone_min_reactions]
    low = price if bar_low is None else bar_low
    high = price if bar_high is None else bar_high
    for zone in candidates:
        if bar_reaches_zone(
            low=low,
            high=high,
            close=price,
            zone=zone,
            atr=atr_1h,
            params=params,
        ):
            return zone
    return None


def next_opposing_zone(
    zones: list[TcpZone],
    direction: str,
    price: float,
) -> TcpZone | None:
    """Nearest opposing zone that could cap take-profit."""
    if direction == TcpDirection.LONG.value:
        resistances = [
            z for z in zones if z.kind == "resistance" and z.low > price
        ]
        if not resistances:
            return None
        return min(resistances, key=lambda z: z.low)
    supports = [z for z in zones if z.kind == "support" and z.high < price]
    if not supports:
        return None
    return max(supports, key=lambda z: z.high)