"""15m consolidation qualification for an already established trend.

Boundaries are computed only from the bars inside the candidate window.
Callers freeze the returned object and must not rebuild it from later bars.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from research.swinging.trend_consolidation_params import (
    TrendConsolidationParams,
    resolve_params,
)
from research.swinging.trend_consolidation_patterns import consolidation_pattern_hits
from research.swinging.trend_detector import as_float, band_half

VALID_BULLISH = "VALID_BULLISH_CONSOLIDATION"
VALID_BEARISH = "VALID_BEARISH_CONSOLIDATION"
WEAK = "WEAK_CONSOLIDATION"
INVALID = "INVALID_CONSOLIDATION"
EXPIRED = "CONSOLIDATION_EXPIRED"


@dataclass(frozen=True)
class Consolidation:
    """One candidate range and the measurements stored with it.

    Attributes:
        classification: Validity label. Only the ``VALID_*`` labels may
            advance to breakout monitoring.
        direction: ``long`` or ``short``.
        start_index: First included 15m positional index.
        end_index: Last included 15m positional index.
        start_timestamp: Open time of the first bar.
        last_timestamp: Open time of the last completed bar.
        high: Highest high inside the window. Frozen with the object.
        low: Lowest low inside the window. Frozen with the object.
        midpoint: Midpoint of ``high`` and ``low``.
        duration_bars: Completed bars in the window.
        range_width: ``high - low``.
        range_atr: Width divided by ATR at the window end.
        atr: ATR used to normalize the window.
        atr_contraction_ratio: Window ATR divided by the prior impulse ATR.
        bb_percentile: Bollinger bandwidth percentile at the window end.
        volume_ratio: Mean window volume divided by mean impulse volume.
        median_range_contracted: True when the median bar range shrank.
        quality_score: Research score in ``[0, 100]`` for this candidate.
        structural_invalidation: Price that would break the higher-timeframe
            structure. Support for a long, resistance for a short.
        frozen: True once the caller has locked the boundaries.
    """

    classification: str
    direction: str
    start_index: int
    end_index: int
    start_timestamp: str
    last_timestamp: str
    high: float
    low: float
    midpoint: float
    duration_bars: int
    range_width: float
    range_atr: float
    atr: float
    atr_contraction_ratio: float
    bb_percentile: float
    volume_ratio: float
    median_range_contracted: bool
    quality_score: float
    structural_invalidation: float | None
    frozen: bool = False


def _stamp(value: object) -> str:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.isoformat()


def _atr_at(frame: pd.DataFrame, index: int) -> float:
    if "atr_14" in frame.columns:
        value = as_float(frame["atr_14"].iloc[index], default=0.0)
        if value > 0.0:
            return value
    window = frame.iloc[max(0, index - 13) : index + 1]
    previous = frame["close"].shift(1)
    true_range = pd.concat(
        [
            window["high"] - window["low"],
            (window["high"] - previous.loc[window.index]).abs(),
            (window["low"] - previous.loc[window.index]).abs(),
        ],
        axis=1,
    ).max(axis=1)
    value = float(true_range.mean()) if len(true_range) else 0.0
    if value > 0.0:
        return value
    close = as_float(frame["close"].iloc[index], default=1.0)
    return max(abs(close) * 0.01, 1e-9)


def _bb_percentile(frame: pd.DataFrame, end: int, period: int) -> float:
    if "bb_width" in frame.columns:
        width = pd.to_numeric(frame["bb_width"], errors="coerce")
        history = width.iloc[: end + 1].dropna()
        if history.empty:
            return 100.0
        current = float(history.iloc[-1])
        return float((history <= current).mean() * 100.0)
    close = pd.to_numeric(frame["close"], errors="coerce")
    if end + 1 < period:
        return 100.0
    mid = close.rolling(period).mean()
    deviation = close.rolling(period).std(ddof=0)
    width = (4.0 * deviation) / mid.replace(0.0, pd.NA)
    history = width.iloc[: end + 1].dropna()
    if history.empty:
        return 100.0
    current = float(history.iloc[-1])
    return float((history <= current).mean() * 100.0)


def _quality(
    *,
    range_ok: bool,
    atr_ok: bool,
    bb_ok: bool,
    volume_ok: bool,
    median_ok: bool,
    preserved: bool,
) -> float:
    score = 0.0
    if range_ok:
        score += 30.0
    if preserved:
        score += 20.0
    if atr_ok:
        score += 20.0
    if bb_ok:
        score += 15.0
    if median_ok:
        score += 10.0
    if volume_ok:
        score += 5.0
    return score


def measure_window(
    frame: pd.DataFrame,
    start: int,
    end: int,
    direction: str,
    *,
    support: float | None = None,
    resistance: float | None = None,
    level_atr: float | None = None,
    params: TrendConsolidationParams | None = None,
) -> Consolidation:
    """Measure one inclusive 15m window.

    Args:
        frame: Closed 15m candles. Indicator columns are used when present.
        start: First positional index.
        end: Last positional index. This bar must already be closed.
        direction: ``long`` or ``short``.
        support: 1h support midpoint. A long range may trade inside the
            half-ATR band and stays valid until its low breaks the far edge.
        resistance: 1h resistance midpoint. A short range may trade inside
            the band and stays valid until its high breaks the far edge.
        level_atr: ATR that sizes the band. Missing ATR keeps the edge on
            the midpoint.
        params: Thresholds.

    Returns:
        Candidate. ``frozen`` is false until ``freeze`` is called.
    """
    resolved = params if params is not None else resolve_params()
    start = int(start)
    end = int(end)
    window = frame.iloc[start : end + 1]
    high = float(window["high"].max())
    low = float(window["low"].min())
    width = high - low
    atr = _atr_at(frame, end)
    range_atr = width / atr if atr > 0.0 else float("inf")
    duration = end - start + 1
    impulse_end = start
    impulse_start = max(0, start - resolved.impulse_bars)
    impulse = frame.iloc[impulse_start:impulse_end]
    if impulse.empty:
        impulse_atr = atr
        impulse_volume = float(window["volume"].mean())
        impulse_median = float((window["high"] - window["low"]).median())
    else:
        impulse_atr = float(
            pd.Series([_atr_at(frame, int(i)) for i in range(impulse_start, impulse_end)]).mean()
        )
        impulse_volume = float(pd.to_numeric(impulse["volume"], errors="coerce").mean())
        impulse_median = float((impulse["high"] - impulse["low"]).median())
    if impulse_atr <= 0.0:
        impulse_atr = atr
    contraction = atr / impulse_atr
    volume_mean = float(pd.to_numeric(window["volume"], errors="coerce").mean())
    volume_ratio = volume_mean / impulse_volume if impulse_volume > 0.0 else 1.0
    median_range = float((window["high"] - window["low"]).median())
    median_ok = bool(impulse_median > 0.0 and median_range < impulse_median)
    bb_percentile = _bb_percentile(frame, end, resolved.bollinger_period)
    prices = window.loc[:, ["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
    finite = bool(prices.notna().all().all())
    ordered = bool((window["high"] >= window["low"]).all())
    positive = bool((pd.to_numeric(window["close"], errors="coerce") > 0).all())
    enough_history = start >= resolved.impulse_bars and end >= resolved.bollinger_period - 1
    range_ok = resolved.min_range_atr <= range_atr <= resolved.max_range_atr
    if not resolved.require_range_width:
        range_ok = width > 0.0 and finite
    atr_ok = contraction <= resolved.atr_contraction_ratio
    if not resolved.require_atr_contraction:
        atr_ok = True
    bb_ok = bb_percentile <= resolved.bollinger_bandwidth_percentile
    if not resolved.require_bollinger:
        bb_ok = True
    volume_ok = volume_ratio <= resolved.volume_contraction_ratio
    half = band_half(level_atr)
    invalidation = support if direction == "long" else resistance
    if direction == "long":
        edge = None if support is None else float(support) - half
        preserved = edge is None or low >= edge
    else:
        edge = None if resistance is None else float(resistance) + half
        preserved = edge is None or high <= edge
    votes = sum(1 for item in (atr_ok, bb_ok, median_ok) if item)
    end_row = window.iloc[-1].to_dict()
    pattern_hits = consolidation_pattern_hits(end_row, direction)
    pattern_ok = bool(pattern_hits) or not resolved.use_pattern_confirmation
    if (
        resolved.use_pattern_confirmation
        and pattern_hits
        and resolved.pattern_consolidation_boost > 0.0
    ):
        votes = min(3, votes + 1)
    if not finite or not ordered or not positive or width <= 0.0 or not enough_history:
        classification = INVALID
    elif duration > resolved.max_consolidation_bars:
        classification = EXPIRED
    elif duration < resolved.min_consolidation_bars:
        classification = INVALID
    elif not preserved:
        classification = INVALID
    elif resolved.require_pattern_consolidation and not pattern_ok:
        classification = INVALID
    elif not range_ok:
        classification = INVALID
    elif resolved.require_volume_contraction and not volume_ok:
        classification = WEAK
    elif votes >= 2:
        classification = VALID_BULLISH if direction == "long" else VALID_BEARISH
    else:
        classification = WEAK
    quality = _quality(
        range_ok=range_ok,
        atr_ok=atr_ok,
        bb_ok=bb_ok,
        volume_ok=volume_ok,
        median_ok=median_ok,
        preserved=preserved,
    )
    if pattern_hits:
        quality = min(100.0, quality + float(resolved.pattern_consolidation_boost))
    return Consolidation(
        classification=classification,
        direction=direction,
        start_index=start,
        end_index=end,
        start_timestamp=_stamp(frame["time"].iloc[start]),
        last_timestamp=_stamp(frame["time"].iloc[end]),
        high=high,
        low=low,
        midpoint=(high + low) / 2.0,
        duration_bars=duration,
        range_width=width,
        range_atr=float(range_atr),
        atr=atr,
        atr_contraction_ratio=float(contraction),
        bb_percentile=float(bb_percentile),
        volume_ratio=float(volume_ratio),
        median_range_contracted=median_ok,
        quality_score=quality,
        structural_invalidation=invalidation,
        frozen=False,
    )


def freeze(candidate: Consolidation) -> Consolidation:
    """Lock boundaries so later candles cannot redefine them.

    Args:
        candidate: Window measurement.

    Returns:
        The same measurements with ``frozen`` set.
    """
    return Consolidation(
        classification=candidate.classification,
        direction=candidate.direction,
        start_index=candidate.start_index,
        end_index=candidate.end_index,
        start_timestamp=candidate.start_timestamp,
        last_timestamp=candidate.last_timestamp,
        high=candidate.high,
        low=candidate.low,
        midpoint=candidate.midpoint,
        duration_bars=candidate.duration_bars,
        range_width=candidate.range_width,
        range_atr=candidate.range_atr,
        atr=candidate.atr,
        atr_contraction_ratio=candidate.atr_contraction_ratio,
        bb_percentile=candidate.bb_percentile,
        volume_ratio=candidate.volume_ratio,
        median_range_contracted=candidate.median_range_contracted,
        quality_score=candidate.quality_score,
        structural_invalidation=candidate.structural_invalidation,
        frozen=True,
    )


def best_window(
    frame: pd.DataFrame,
    end: int,
    direction: str,
    *,
    support: float | None = None,
    resistance: float | None = None,
    level_atr: float | None = None,
    params: TrendConsolidationParams | None = None,
) -> Consolidation | None:
    """Choose the highest-scoring window that ends on a closed bar.

    Args:
        frame: Closed 15m candles.
        end: Last positional index that may be included.
        direction: ``long`` or ``short``.
        support: 1h support midpoint.
        resistance: 1h resistance midpoint.
        level_atr: ATR that sizes the allowed band around the midpoint.
        params: Thresholds.

    Returns:
        The best valid window, otherwise the best weak window, otherwise
        ``None`` when every length is invalid.
    """
    resolved = params if params is not None else resolve_params()
    if end < resolved.min_consolidation_bars - 1:
        return None
    valid: list[Consolidation] = []
    weak: list[Consolidation] = []
    shortest = resolved.min_consolidation_bars
    longest = min(resolved.max_consolidation_bars, end + 1)
    for length in range(shortest, longest + 1):
        start = end - length + 1
        candidate = measure_window(
            frame,
            start,
            end,
            direction,
            support=support,
            resistance=resistance,
            level_atr=level_atr,
            params=resolved,
        )
        if candidate.classification in (VALID_BULLISH, VALID_BEARISH):
            valid.append(candidate)
        elif candidate.classification == WEAK:
            weak.append(candidate)
    pool = valid or weak
    if not pool:
        return None
    return max(pool, key=lambda item: (item.quality_score, -item.range_atr))
