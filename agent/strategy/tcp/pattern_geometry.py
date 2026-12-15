"""Pattern-specific boundaries for TCP PatternHit (tcp-v2.1)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.signal import argrelextrema
from scipy.stats import linregress

from agent.strategy.tcp.helpers import row_atr

GEOMETRY_VERSION = "tcp-geometry-v1"
POLE_BARS = 10
FLAG_BARS = 20
TRIANGLE_LOOKBACK = 40
REVERSAL_LOOKBACK = 60
PIVOT_ORDER = 5


@dataclass(frozen=True)
class GeometryResult:
    """Trading-relevant levels for one chart pattern."""

    boundary_high: float
    boundary_low: float
    breakout_level: float
    invalidation_price: float
    neckline: float | None
    quality: float
    metadata: dict[str, object]


def _safe_atr(bar: object, price: float) -> float:
    atr = row_atr(bar) if bar is not None else 0.0
    if atr <= 0.0:
        return max(abs(price) * 0.01, 1e-9)
    return atr


def _flag_geometry(
    window: pd.DataFrame,
    last_idx: int,
    *,
    bullish: bool,
    pole_bars: int = POLE_BARS,
    flag_bars: int = FLAG_BARS,
) -> GeometryResult | None:
    if last_idx < pole_bars + flag_bars:
        return None
    closes = window["close"].values.astype(float)
    highs = window["high"].values.astype(float)
    lows = window["low"].values.astype(float)
    bar = window.iloc[last_idx]
    atr = _safe_atr(bar, float(closes[last_idx]))
    pole_start = last_idx - pole_bars - flag_bars
    pole_end = last_idx - flag_bars
    if pole_start < 0 or pole_end <= pole_start:
        return None
    flag_slice = slice(pole_end, last_idx)
    flag_high = float(np.max(highs[flag_slice]))
    flag_low = float(np.min(lows[flag_slice]))
    pole_move = closes[pole_end - 1] - closes[pole_start]
    pole_magnitude = abs(pole_move) / max(atr * pole_bars, 1e-9)
    quality = min(1.0, 0.45 + pole_magnitude * 0.12)
    if bullish:
        breakout_level = flag_high
        invalidation = flag_low - 0.2 * atr
    else:
        breakout_level = flag_low
        invalidation = flag_high + 0.2 * atr
    return GeometryResult(
        boundary_high=flag_high,
        boundary_low=flag_low,
        breakout_level=breakout_level,
        invalidation_price=invalidation,
        neckline=None,
        quality=quality,
        metadata={
            "geometry_version": GEOMETRY_VERSION,
            "pole_start": pole_start,
            "pole_end": pole_end,
            "flag_bars": flag_bars,
        },
    )


def _triangle_geometry(window: pd.DataFrame, last_idx: int) -> GeometryResult | None:
    if last_idx < TRIANGLE_LOOKBACK:
        return None
    highs = window["high"].values.astype(float)
    lows = window["low"].values.astype(float)
    start = last_idx - TRIANGLE_LOOKBACK + 1
    segment_h = highs[start : last_idx + 1]
    segment_l = lows[start : last_idx + 1]
    x = np.arange(len(segment_h), dtype=float)
    slope_h, intercept_h, _, _, _ = linregress(x, segment_h)
    slope_l, intercept_l, _, _, _ = linregress(x, segment_l)
    xi = float(len(segment_h) - 1)
    upper = float(intercept_h + slope_h * xi)
    lower = float(intercept_l + slope_l * xi)
    bar = window.iloc[last_idx]
    atr = _safe_atr(bar, float(window["close"].iloc[last_idx]))
    if slope_h < 0 and slope_l > 0:
        direction_hint = "sym"
    elif abs(slope_h) < 0.1 * atr and slope_l > 0:
        direction_hint = "asc"
    elif slope_h < 0 and abs(slope_l) < 0.1 * atr:
        direction_hint = "desc"
    else:
        direction_hint = "unknown"
    quality = 0.55
    if direction_hint in ("asc", "desc", "sym"):
        quality = 0.62
    breakout_level = upper if direction_hint in ("asc", "sym") else lower
    invalidation = lower - 0.2 * atr if direction_hint in ("asc", "sym") else upper + 0.2 * atr
    return GeometryResult(
        boundary_high=upper,
        boundary_low=lower,
        breakout_level=breakout_level,
        invalidation_price=invalidation,
        neckline=(upper + lower) / 2.0,
        quality=quality,
        metadata={"geometry_version": GEOMETRY_VERSION, "triangle_kind": direction_hint},
    )


def _double_geometry(
    window: pd.DataFrame,
    last_idx: int,
    *,
    bottom: bool,
) -> GeometryResult | None:
    if last_idx < REVERSAL_LOOKBACK:
        return None
    highs = window["high"].values.astype(float)
    lows = window["low"].values.astype(float)
    closes = window["close"].values.astype(float)
    bar = window.iloc[last_idx]
    atr = _safe_atr(bar, float(closes[last_idx]))
    order = PIVOT_ORDER
    if bottom:
        pivots = argrelextrema(lows, np.less, order=order)[0]
        pivots = pivots[(pivots >= last_idx - REVERSAL_LOOKBACK) & (pivots < last_idx)]
        if len(pivots) < 2:
            return None
        i1, i2 = int(pivots[-2]), int(pivots[-1])
        l1, l2 = lows[i1], lows[i2]
        if abs(l1 - l2) > atr * 0.5 or (i2 - i1) < 5:
            return None
        neckline = float(np.max(highs[i1 : i2 + 1]))
        boundary_low = float(min(l1, l2))
        boundary_high = neckline
        breakout_level = neckline
        invalidation = boundary_low - 0.2 * atr
    else:
        pivots = argrelextrema(highs, np.greater, order=order)[0]
        pivots = pivots[(pivots >= last_idx - REVERSAL_LOOKBACK) & (pivots < last_idx)]
        if len(pivots) < 2:
            return None
        i1, i2 = int(pivots[-2]), int(pivots[-1])
        h1, h2 = highs[i1], highs[i2]
        if abs(h1 - h2) > atr * 0.5 or (i2 - i1) < 5:
            return None
        neckline = float(np.min(lows[i1 : i2 + 1]))
        boundary_high = float(max(h1, h2))
        boundary_low = neckline
        breakout_level = neckline
        invalidation = boundary_high + 0.2 * atr
    dist_feat = abs(closes[last_idx] - breakout_level) / atr if atr > 0 else 0.0
    quality = min(1.0, 0.5 + max(0.0, 1.0 - dist_feat) * 0.25)
    return GeometryResult(
        boundary_high=boundary_high,
        boundary_low=boundary_low,
        breakout_level=breakout_level,
        invalidation_price=invalidation,
        neckline=neckline,
        quality=quality,
        metadata={"geometry_version": GEOMETRY_VERSION, "pivot_pair": (i1, i2)},
    )


def _hs_geometry(window: pd.DataFrame, last_idx: int, *, inverse: bool) -> GeometryResult | None:
    if last_idx < REVERSAL_LOOKBACK:
        return None
    highs = window["high"].values.astype(float)
    lows = window["low"].values.astype(float)
    closes = window["close"].values.astype(float)
    bar = window.iloc[last_idx]
    atr = _safe_atr(bar, float(closes[last_idx]))
    if inverse:
        pivots = argrelextrema(lows, np.less, order=PIVOT_ORDER)[0]
        pivots = pivots[(pivots >= last_idx - REVERSAL_LOOKBACK) & (pivots < last_idx)]
        if len(pivots) < 3:
            return None
        t1, t2, t3 = int(pivots[-3]), int(pivots[-2]), int(pivots[-1])
        p1, p2, p3 = lows[t1], lows[t2], lows[t3]
        if not (p2 < p1 and p2 < p3 and abs(p1 - p3) < atr):
            return None
        neckline = float((highs[t1] + highs[t3]) / 2.0)
        boundary_low = float(p2)
        boundary_high = neckline
        breakout_level = neckline
        invalidation = boundary_low - 0.2 * atr
    else:
        pivots = argrelextrema(highs, np.greater, order=PIVOT_ORDER)[0]
        pivots = pivots[(pivots >= last_idx - REVERSAL_LOOKBACK) & (pivots < last_idx)]
        if len(pivots) < 3:
            return None
        p1_i, p2_i, p3_i = int(pivots[-3]), int(pivots[-2]), int(pivots[-1])
        h1, h2, h3 = highs[p1_i], highs[p2_i], highs[p3_i]
        if not (h2 > h1 and h2 > h3 and abs(h1 - h3) < atr):
            return None
        neckline = float((lows[p1_i] + lows[p3_i]) / 2.0)
        boundary_high = float(h2)
        boundary_low = neckline
        breakout_level = neckline
        invalidation = boundary_high + 0.2 * atr
    return GeometryResult(
        boundary_high=boundary_high,
        boundary_low=boundary_low,
        breakout_level=breakout_level,
        invalidation_price=invalidation,
        neckline=neckline,
        quality=0.58,
        metadata={"geometry_version": GEOMETRY_VERSION},
    )


def _fallback_geometry(
    window: pd.DataFrame,
    last_idx: int,
    *,
    direction: str,
    atr: float,
) -> GeometryResult:
    start = max(0, last_idx - 20)
    segment = window.iloc[start : last_idx + 1]
    high_b = float(segment["high"].max())
    low_b = float(segment["low"].min())
    long_side = direction == "LONG"
    invalidation = low_b - 0.5 * atr if long_side else high_b + 0.5 * atr
    breakout = high_b if long_side else low_b
    return GeometryResult(
        boundary_high=high_b,
        boundary_low=low_b,
        breakout_level=breakout,
        invalidation_price=invalidation,
        neckline=(high_b + low_b) / 2.0,
        quality=0.5,
        metadata={"geometry_version": GEOMETRY_VERSION, "fallback": True},
    )


def geometry_for_pattern(
    window: pd.DataFrame,
    last_idx: int,
    pattern_key: str,
    *,
    direction: str,
    strength: float | None = None,
) -> GeometryResult:
    """Compute pattern-specific boundaries for the bar at last_idx."""
    bar = window.iloc[last_idx]
    atr = _safe_atr(bar, float(window["close"].iloc[last_idx]))
    geom: GeometryResult | None = None
    if pattern_key == "chp_bull_flag":
        geom = _flag_geometry(window, last_idx, bullish=True)
    elif pattern_key == "chp_bear_flag":
        geom = _flag_geometry(window, last_idx, bullish=False)
    elif pattern_key in ("chp_asc_triangle", "chp_desc_triangle", "chp_sym_triangle"):
        geom = _triangle_geometry(window, last_idx)
    elif pattern_key == "chp_double_bottom":
        geom = _double_geometry(window, last_idx, bottom=True)
    elif pattern_key == "chp_double_top":
        geom = _double_geometry(window, last_idx, bottom=False)
    elif pattern_key == "chp_ihs_detected":
        geom = _hs_geometry(window, last_idx, inverse=True)
    elif pattern_key == "chp_hs_detected":
        geom = _hs_geometry(window, last_idx, inverse=False)
    if geom is None:
        geom = _fallback_geometry(window, last_idx, direction=direction, atr=atr)
    if strength is not None and strength > 0:
        boosted = min(1.0, geom.quality * 0.7 + min(1.0, strength) * 0.3)
        geom = GeometryResult(
            boundary_high=geom.boundary_high,
            boundary_low=geom.boundary_low,
            breakout_level=geom.breakout_level,
            invalidation_price=geom.invalidation_price,
            neckline=geom.neckline,
            quality=boosted,
            metadata=geom.metadata,
        )
    return geom