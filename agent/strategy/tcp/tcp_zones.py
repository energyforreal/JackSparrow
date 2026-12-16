"""1H structural support and resistance zones for TCP."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping

import numpy as np
import pandas as pd

from agent.strategy.tcp.contract import (
    TcpDirection,
    TcpParams,
    ZoneIntegrity,
    ZoneQualityComponents,
)
from agent.strategy.tcp.helpers import row_atr


@dataclass(frozen=True)
class ZoneSelectionResult:
    """Outcome of relevance-first zone selection."""

    zone: "TcpZone | None"
    rejected: tuple[dict[str, str], ...] = ()
    relevance_score: float = 0.0


@dataclass(frozen=True)
class TcpZone:
    """Scored structural price zone."""

    zone_id: str
    kind: Literal["support", "resistance"]
    low: float
    high: float
    center: float
    score: float
    pivot_index: int
    timeframe: str = "1h"
    zone_version: int = 1
    pivot_refs: tuple[int, ...] = ()
    provenance: str = "pivot"
    integrity: str = ZoneIntegrity.HOLDING.value
    quality: ZoneQualityComponents | None = None
    relevance_score: float = 0.0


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


def _cluster_pivots(
    pivots: list[tuple[int, float]],
    frame: pd.DataFrame,
    atr: float,
    params: TcpParams,
    kind: Literal["support", "resistance"],
) -> list[tuple[tuple[int, ...], float, float, float]]:
    """Cluster pivots within alpha*ATR; return refs, low, high, center."""
    if not pivots or atr <= 0:
        return []
    tol = params.zone_cluster_alpha * atr
    sorted_p = sorted(pivots, key=lambda x: x[1])
    clusters: list[list[tuple[int, float]]] = []
    for idx, price in sorted_p:
        placed = False
        for cluster in clusters:
            if abs(price - cluster[-1][1]) <= tol:
                cluster.append((idx, price))
                placed = True
                break
        if not placed:
            clusters.append([(idx, price)])
    out: list[tuple[tuple[int, ...], float, float, float]] = []
    for cluster in clusters:
        indices = tuple(p[0] for p in cluster)
        segment = frame.iloc[list(indices)]
        z_low = float(segment["low"].min())
        z_high = float(segment["high"].max())
        center = float(segment["low"].mean() if kind == "support" else segment["high"].mean())
        out.append((indices, z_low, z_high, center))
    return out


def compute_zone_quality(
    reactions: int,
    recency: float,
    *,
    timeframe: str = "1h",
    damage: float = 0.0,
) -> ZoneQualityComponents:
    tf_weight = 1.0 if timeframe == "4h" else 0.75 if timeframe == "1h" else 0.5
    return ZoneQualityComponents(
        reaction_count=min(3.0, float(reactions)),
        reaction_strength=min(1.0, reactions / 3.0),
        recency=recency,
        timeframe_importance=tf_weight,
        structural_confluence=0.5,
        damage=damage,
    )


def compute_zone_relevance(
    zone: TcpZone,
    *,
    direction: str,
    price: float,
    atr: float,
    params: TcpParams,
    pattern_low: float | None = None,
    pattern_high: float | None = None,
    all_zones: list[TcpZone] | None = None,
) -> float:
    """Rel_z: usefulness for current setup (not historical Q_z alone)."""
    if zone.integrity == ZoneIntegrity.BROKEN.value:
        return -1.0
    dist = 0.0
    if zone.low <= price <= zone.high:
        dist = 0.0
    else:
        dist = min(abs(price - zone.low), abs(price - zone.high)) / max(atr, 1e-9)
    direction_ok = (
        zone.kind == "support"
        if direction == TcpDirection.LONG.value
        else zone.kind == "resistance"
    )
    if not direction_ok:
        return -1.0
    rel = max(0.0, 1.0 - dist / max(params.zone_proximity_atr * 2, 0.5))
    if pattern_low is not None and pattern_high is not None:
        overlap = not (pattern_high < zone.low or pattern_low > zone.high)
        if overlap:
            rel += 0.25
    opposing = next_opposing_zone(all_zones or [zone], direction, price)
    if opposing is not None:
        room = (
            opposing.low - price
            if direction == TcpDirection.LONG.value
            else price - opposing.high
        )
        if room >= atr:
            rel += 0.15
        elif room < atr * 0.5:
            rel -= 0.2
    if zone.provenance == "chart":
        rel += 0.1
    return rel


def build_zones(
    frame: pd.DataFrame,
    params: TcpParams,
    *,
    max_age_bars: int = 200,
    timeframe: str = "1h",
) -> list[TcpZone]:
    """Build clustered zones from confirmed pivots."""
    if len(frame) < params.pivot_lookback * 2 + 5:
        return []
    work = frame.reset_index(drop=True)
    low = work["low"].astype(float).to_numpy()
    high = work["high"].astype(float).to_numpy()
    atr_row = row_atr(work.iloc[-1])
    zones: list[TcpZone] = []
    start = max(0, len(work) - max_age_bars)
    low_pivots = [(i, p) for i, p in _confirmed_pivot_lows(low, params.pivot_lookback) if i >= start]
    high_pivots = [(i, p) for i, p in _confirmed_pivot_highs(high, params.pivot_lookback) if i >= start]
    for kind, pivots in (("support", low_pivots), ("resistance", high_pivots)):
        for indices, z_low, z_high, center in _cluster_pivots(
            pivots, work, atr_row, params, kind  # type: ignore[arg-type]
        ):
            first_idx = indices[0]
            reactions = _count_reactions(work, z_low, z_high, start_idx=first_idx)
            recency = 1.0 - min(1.0, (len(work) - 1 - first_idx) / max(max_age_bars, 1))
            q = compute_zone_quality(reactions, recency, timeframe=timeframe)
            zid = f"{kind[:3]}-{timeframe}-c{first_idx}-v1"
            zones.append(
                TcpZone(
                    zone_id=zid,
                    kind=kind,  # type: ignore[arg-type]
                    low=z_low,
                    high=z_high,
                    center=center,
                    score=q.quality_score,
                    pivot_index=first_idx,
                    timeframe=timeframe,
                    zone_version=1,
                    pivot_refs=indices,
                    provenance="pivot_cluster",
                    quality=q,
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
        q = compute_zone_quality(2, 0.8, timeframe=timeframe)
        zones.append(
            TcpZone(
                zone_id=f"{kind[:3]}-{timeframe}-chart-{price:.2f}",
                kind=kind,  # type: ignore[arg-type]
                low=price - half,
                high=price + half,
                center=price,
                score=q.quality_score + 0.5,
                pivot_index=-1,
                timeframe=timeframe,
                provenance="chart",
                quality=q,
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
    q = compute_zone_quality(1, 0.9, timeframe=timeframe)
    return TcpZone(
        zone_id=f"{kind[:3]}-{timeframe}-pattern-{center:.2f}",
        kind=kind,
        low=z_low,
        high=z_high,
        center=center,
        score=q.quality_score + 0.5,
        pivot_index=-1,
        timeframe=timeframe,
        provenance="pattern_range",
        quality=q,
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


def select_zone_relevant(
    zones: list[TcpZone],
    direction: str,
    price: float,
    atr_1h: float,
    params: TcpParams,
    *,
    bar_low: float | None = None,
    bar_high: float | None = None,
    pattern_low: float | None = None,
    pattern_high: float | None = None,
) -> ZoneSelectionResult:
    """Relevance-first zone selection with documented rejections."""
    kind = "support" if direction == TcpDirection.LONG.value else "resistance"
    low = price if bar_low is None else bar_low
    high = price if bar_high is None else bar_high
    rejected: list[dict[str, str]] = []
    ranked: list[tuple[float, float, TcpZone]] = []
    for zone in zones:
        if zone.kind != kind:
            continue
        if zone.integrity == ZoneIntegrity.BROKEN.value:
            rejected.append({"zone_id": zone.zone_id, "reason": "broken"})
            continue
        if zone.score < params.zone_min_reactions:
            rejected.append({"zone_id": zone.zone_id, "reason": "low_q"})
            continue
        if not bar_reaches_zone(
            low=low, high=high, close=price, zone=zone, atr=atr_1h, params=params
        ):
            rejected.append({"zone_id": zone.zone_id, "reason": "no_reach"})
            continue
        rel = compute_zone_relevance(
            zone,
            direction=direction,
            price=price,
            atr=atr_1h,
            params=params,
            pattern_low=pattern_low,
            pattern_high=pattern_high,
            all_zones=zones,
        )
        if rel < 0:
            rejected.append({"zone_id": zone.zone_id, "reason": "low_rel"})
            continue
        ranked.append((rel, zone.score, zone))
    if not ranked:
        return ZoneSelectionResult(None, tuple(rejected))
    ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)
    best = ranked[0][2]
    for rel, _, zone in ranked[1:]:
        rejected.append({"zone_id": zone.zone_id, "reason": "lower_rel"})
    return ZoneSelectionResult(
        TcpZone(
            zone_id=best.zone_id,
            kind=best.kind,
            low=best.low,
            high=best.high,
            center=best.center,
            score=best.score,
            pivot_index=best.pivot_index,
            timeframe=best.timeframe,
            zone_version=best.zone_version,
            pivot_refs=best.pivot_refs,
            provenance=best.provenance,
            integrity=best.integrity,
            quality=best.quality,
            relevance_score=ranked[0][0],
        ),
        tuple(rejected),
        relevance_score=ranked[0][0],
    )


def select_zone(
    zones: list[TcpZone],
    direction: str,
    price: float,
    atr_1h: float,
    params: TcpParams,
    *,
    bar_low: float | None = None,
    bar_high: float | None = None,
    pattern_low: float | None = None,
    pattern_high: float | None = None,
) -> TcpZone | None:
    """Pick the most relevant qualifying zone for the trend direction."""
    result = select_zone_relevant(
        zones,
        direction,
        price,
        atr_1h,
        params,
        bar_low=bar_low,
        bar_high=bar_high,
        pattern_low=pattern_low,
        pattern_high=pattern_high,
    )
    return result.zone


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