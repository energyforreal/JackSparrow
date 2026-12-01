"""15m breakout confirmation against a frozen consolidation boundary.

A close beyond the boundary is not enough. The candle must also show
directional conviction and, when required, expanding volume. A weak close
stays on watch and does not confirm.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import pandas as pd

from research.swinging.consolidation_detector import Consolidation
from research.swinging.trend_consolidation_params import (
    TrendConsolidationParams,
    resolve_params,
)
from research.swinging.trend_consolidation_patterns import breakout_pattern_hits
from research.swinging.trend_detector import TREND_DOWN, TREND_UP, as_float

PENDING = "BREAKOUT_PENDING"
BULLISH_CONFIRMED = "BULLISH_BREAKOUT_CONFIRMED"
BEARISH_CONFIRMED = "BEARISH_BREAKOUT_CONFIRMED"
FAILED = "BREAKOUT_FAILED"
EXPIRED = "BREAKOUT_EXPIRED"
WATCH = "WATCH_BREAKOUT"


@dataclass(frozen=True)
class BreakoutReading:
    """Result of testing one closed 15m candle against a frozen range.

    Attributes:
        state: Pending, watch, confirmed, failed, or expired.
        confirmed: True only for a confirmed directional breakout.
        distance_atr: Close distance beyond the boundary, in ATR.
        body_ratio: Body divided by the full candle range.
        close_location: Close position inside the candle, from the low.
        volume_ratio: Candle volume divided by the prior completed baseline.
        boundary: Frozen price the close had to clear.
        timestamp: Open time of the tested candle.
    """

    state: str
    confirmed: bool
    distance_atr: float
    body_ratio: float
    close_location: float
    volume_ratio: float
    boundary: float
    timestamp: str


def _stamp(value: object) -> str:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.isoformat()


def evaluate_breakout(
    candle: Mapping[str, Any],
    consolidation: Consolidation,
    *,
    volume_baseline: float,
    trend_state: str,
    bars_waited: int = 0,
    params: TrendConsolidationParams | None = None,
) -> BreakoutReading:
    """Test one closed 15m candle against the frozen range.

    Args:
        candle: Closed 15m OHLC and volume. The caller must not pass a
            forming bar.
        consolidation: Frozen range. Its high and low are not recomputed.
        volume_baseline: Mean volume of the prior completed 15m bars.
        trend_state: Current higher-timeframe trend label.
        bars_waited: Completed 15m bars since the range was locked.
        params: Thresholds.

    Returns:
        Breakout reading. Watch and pending readings are not confirmed.
    """
    resolved = params if params is not None else resolve_params()
    atr = consolidation.atr if consolidation.atr > 0.0 else 1e-9
    buffer = resolved.breakout_buffer_atr * atr
    open_ = as_float(candle.get("open"))
    high = as_float(candle.get("high"))
    low = as_float(candle.get("low"))
    close = as_float(candle.get("close"))
    volume = as_float(candle.get("volume"))
    span = max(high - low, 1e-9)
    body_ratio = abs(close - open_) / span
    close_location = (close - low) / span
    baseline = volume_baseline if volume_baseline > 0.0 else volume
    volume_ratio = volume / baseline if baseline > 0.0 else 0.0
    long = consolidation.direction == "long"
    boundary = consolidation.high if long else consolidation.low
    if long:
        cleared = close > consolidation.high + buffer
        distance = (close - consolidation.high) / atr
        failed_close = close < consolidation.low
        trend_ok = trend_state == TREND_UP
        directional = close > open_ and close_location >= resolved.breakout_close_location_min
    else:
        cleared = close < consolidation.low - buffer
        distance = (consolidation.low - close) / atr
        failed_close = close > consolidation.high
        trend_ok = trend_state == TREND_DOWN
        directional = close < open_ and (1.0 - close_location) >= (
            resolved.breakout_close_location_min
        )
    volume_ok = volume_ratio >= resolved.breakout_volume_ratio
    body_ok = body_ratio >= resolved.breakout_body_ratio_min
    side = "long" if long else "short"
    if resolved.use_pattern_confirmation and breakout_pattern_hits(candle, side):
        body_floor = resolved.breakout_body_ratio_min * 0.85
        if not body_ok and body_ratio >= body_floor:
            body_ok = True
        if not volume_ok:
            volume_ok = True
    if not resolved.require_breakout_confirmation:
        volume_ok = True
        body_ok = True
        directional = True
    timestamp = _stamp(candle.get("time")) if candle.get("time") is not None else ""
    confirmed = bool(cleared and directional and body_ok and volume_ok and trend_ok)
    if bars_waited > resolved.breakout_wait_bars and not confirmed:
        state = EXPIRED
    elif failed_close or (cleared and not trend_ok):
        state = FAILED
    elif confirmed:
        state = BULLISH_CONFIRMED if long else BEARISH_CONFIRMED
    elif cleared:
        state = WATCH
    else:
        state = PENDING
    return BreakoutReading(
        state=state,
        confirmed=confirmed,
        distance_atr=float(distance),
        body_ratio=float(body_ratio),
        close_location=float(close_location),
        volume_ratio=float(volume_ratio),
        boundary=float(boundary),
        timestamp=timestamp,
    )
