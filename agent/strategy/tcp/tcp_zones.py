"""1H structural support and resistance zones for TCP."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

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


def select_zone(
    zones: list[TcpZone],
    direction: str,
    price: float,
    atr_1h: float,
    params: TcpParams,
) -> TcpZone | None:
    """Pick the best qualifying zone for the trend direction."""
    kind = "support" if direction == TcpDirection.LONG.value else "resistance"
    candidates = [z for z in zones if z.kind == kind and z.score >= params.zone_min_reactions]
    for zone in candidates:
        if price_near_zone(price, zone, atr_1h, params):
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