"""5m retest of a frozen breakout boundary.

A confirmed breakout does not authorize an entry. Price must trade back to
the broken boundary and close back on the breakout side of it.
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
from research.swinging.trend_consolidation_patterns import retest_pattern_hits
from research.swinging.trend_detector import TREND_DOWN, TREND_UP, as_float

RETEST_PENDING = "RETEST_PENDING"
RETEST_CONFIRMED = "RETEST_CONFIRMED"
RETEST_FAILED = "RETEST_FAILED"
RETEST_EXPIRED = "RETEST_EXPIRED"


@dataclass(frozen=True)
class RetestReading:
    """Result of one closed 5m candle inside the retest window.

    Attributes:
        state: Pending, confirmed, failed, or expired.
        successful: True when the boundary was tested and held.
        candle_confirmed: True for a rejection candle with volume support.
        extreme: Retest low for a long, or retest high for a short.
        distance_atr: Distance from the close to the broken boundary.
        body_ratio: Body divided by the candle range.
        close_location: Close position inside the candle, from the low.
        volume_ratio: Candle volume divided by the prior 5m baseline.
        timestamp: Open time of the tested candle.
    """

    state: str
    successful: bool
    candle_confirmed: bool
    extreme: float
    distance_atr: float
    body_ratio: float
    close_location: float
    volume_ratio: float
    timestamp: str


def _stamp(value: object) -> str:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.isoformat()


def _rejection(
    long: bool,
    body_ratio: float,
    close_location: float,
    lower_wick: float,
    body: float,
) -> bool:
    if long:
        hammer = lower_wick >= 2.0 * max(body, 1e-9) and close_location >= 0.6
        strong = body_ratio >= 0.5 and close_location >= 0.6
        return hammer or strong
    upper_location = 1.0 - close_location
    hammer = lower_wick >= 2.0 * max(body, 1e-9) and upper_location >= 0.6
    strong = body_ratio >= 0.5 and upper_location >= 0.6
    return hammer or strong


def evaluate_retest(
    candle: Mapping[str, Any],
    consolidation: Consolidation,
    *,
    bars_since_breakout: int,
    trend_state: str,
    volume_baseline: float,
    extended: bool = False,
    params: TrendConsolidationParams | None = None,
) -> RetestReading:
    """Test one closed 5m candle for a hold of the broken boundary.

    Args:
        candle: Closed 5m OHLC and volume.
        consolidation: Frozen range whose broken side is being retested.
        bars_since_breakout: Completed 5m bars after the breakout close.
            The breakout bar itself is not counted.
        trend_state: Current higher-timeframe trend label.
        volume_baseline: Mean volume of the prior completed 5m bars.
        extended: True when price already ran too far from the boundary.
        params: Thresholds.

    Returns:
        Retest reading. Failure and expiry are not entries.
    """
    resolved = params if params is not None else resolve_params()
    atr = consolidation.atr if consolidation.atr > 0.0 else 1e-9
    tolerance = resolved.retest_tolerance_atr * atr
    open_ = as_float(candle.get("open"))
    high = as_float(candle.get("high"))
    low = as_float(candle.get("low"))
    close = as_float(candle.get("close"))
    volume = as_float(candle.get("volume"))
    span = max(high - low, 1e-9)
    body = abs(close - open_)
    body_ratio = body / span
    close_location = (close - low) / span
    if consolidation.direction == "long":
        lower_wick = min(open_, close) - low
    else:
        lower_wick = high - max(open_, close)
    baseline = volume_baseline if volume_baseline > 0.0 else volume
    volume_ratio = volume / baseline if baseline > 0.0 else 0.0
    long = consolidation.direction == "long"
    boundary = consolidation.high if long else consolidation.low
    if long:
        entered = consolidation.high - tolerance <= low <= consolidation.high
        held = close > consolidation.high
        wrong_close = close < consolidation.high
        chased = high > consolidation.high + resolved.max_chase_atr * atr
        trend_ok = trend_state == TREND_UP
        bullish = close > open_
        extreme = low
        distance = (close - consolidation.high) / atr
    else:
        entered = consolidation.low <= high <= consolidation.low + tolerance
        held = close < consolidation.low
        wrong_close = close > consolidation.low
        chased = low < consolidation.low - resolved.max_chase_atr * atr
        trend_ok = trend_state == TREND_DOWN
        bullish = close < open_
        extreme = high
        distance = (consolidation.low - close) / atr
    shape = _rejection(long, body_ratio, close_location, lower_wick, body) and bullish
    side = "long" if long else "short"
    pattern_ok = bool(retest_pattern_hits(candle, side))
    volume_ok = volume_ratio >= resolved.confirm_volume_ratio
    candle_confirmed = bool(shape and volume_ok)
    if (
        resolved.use_pattern_confirmation
        and pattern_ok
        and entered
        and held
        and trend_ok
        and not extended
        and not chased
    ):
        candle_confirmed = True
    elif resolved.use_pattern_confirmation and pattern_ok and shape and volume_ok:
        candle_confirmed = True
    if not resolved.require_candle_confirmation:
        candle_confirmed = True
    if long:
        deep_fail = low < consolidation.high - tolerance
    else:
        deep_fail = high > consolidation.low + tolerance
    held_test = bool(entered and held and trend_ok and not extended and not chased)
    timestamp = _stamp(candle.get("time")) if candle.get("time") is not None else ""
    if extended or chased or bars_since_breakout > resolved.retest_observation_bars:
        state = RETEST_EXPIRED
        successful = False
    elif not trend_ok or (entered and wrong_close) or (deep_fail and wrong_close):
        state = RETEST_FAILED
        successful = False
    elif held_test and candle_confirmed:
        state = RETEST_CONFIRMED
        successful = True
    else:
        state = RETEST_PENDING
        successful = False
    return RetestReading(
        state=state,
        successful=successful and state == RETEST_CONFIRMED,
        candle_confirmed=candle_confirmed,
        extreme=float(extreme),
        distance_atr=float(distance),
        body_ratio=float(body_ratio),
        close_location=float(close_location),
        volume_ratio=float(volume_ratio),
        timestamp=timestamp,
    )
