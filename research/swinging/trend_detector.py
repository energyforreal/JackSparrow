"""4h trend and 1h structure gate for the trend-consolidation study.

The detector reads closed-bar indicator columns. It does not look at a
forming candle and it does not place an order.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from research.swinging.trend_consolidation_params import (
    TrendConsolidationParams,
    resolve_params,
)

TREND_UP = "TREND_UP"
TREND_DOWN = "TREND_DOWN"
NOT_TRENDING = "NOT_TRENDING"
TREND_INVALIDATED = "TREND_INVALIDATED"


def as_float(value: object, default: float = 0.0) -> float:
    """Coerce a cell to a finite float.

    Args:
        value: Raw cell.
        default: Value used when the cell is missing or not finite.

    Returns:
        Finite float.
    """
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


@dataclass(frozen=True)
class TrendReading:
    """Directional bias after the 4h and 1h checks.

    Attributes:
        state: ``TREND_UP``, ``TREND_DOWN``, ``NOT_TRENDING``, or
            ``TREND_INVALIDATED``.
        direction: ``long``, ``short``, or ``neutral``.
        strength: Share of the five 4h conditions that passed, in ``[0, 1]``.
        structural_bias: Signed 1h structure bias.
        last_bos_bars: Age of the last 1h break of structure.
        last_choch_bars: Age of the last 1h change of character.
        swing_high: Latest 1h swing high, when the column is present.
        swing_low: Latest 1h swing low, when the column is present.
        support: 1h support used as the long invalidation level.
        resistance: 1h resistance used as the short invalidation level.
        aligned: True when 1h structure agrees with the 4h trend.
        invalidated: True when an opposing change of character is in force.
    """

    state: str
    direction: str
    strength: float
    structural_bias: float
    last_bos_bars: float
    last_choch_bars: float
    swing_high: float | None
    swing_low: float | None
    support: float | None
    resistance: float | None
    aligned: bool
    invalidated: bool


def _optional_price(row: Mapping[str, Any], name: str) -> float | None:
    if name not in row or row.get(name) is None:
        return None
    value = as_float(row.get(name), default=float("nan"))
    if value != value or value <= 0.0:
        return None
    return value


def _primary_conditions(
    row: Mapping[str, Any],
    params: TrendConsolidationParams,
) -> tuple[str, float]:
    """Score the five 4h conditions for each side.

    Args:
        row: One closed 4h bar.
        params: Thresholds. ``adx_min`` is the trend floor.

    Returns:
        Direction label and the fraction of conditions met on that side.
        The label is ``NOT_TRENDING`` unless every condition on one side
        passes.
    """
    close = as_float(row.get("close"))
    ema20 = as_float(row.get("ema_20"))
    ema50 = as_float(row.get("ema_50"))
    ema200 = as_float(row.get("ema_200"))
    slope = as_float(row.get("ema_20_slope"))
    adx = as_float(row.get("adx_14"))
    plus_di = as_float(row.get("plus_di"))
    minus_di = as_float(row.get("minus_di"))
    bullish = (
        ema20 > ema50 > ema200,
        close > ema20,
        slope > 0.0,
        adx >= params.adx_min,
        plus_di > minus_di,
    )
    bearish = (
        ema20 < ema50 < ema200,
        close < ema20,
        slope < 0.0,
        adx >= params.adx_min,
        minus_di > plus_di,
    )
    bull_hits = sum(1 for item in bullish if item)
    bear_hits = sum(1 for item in bearish if item)
    if all(bullish):
        return TREND_UP, bull_hits / 5.0
    if all(bearish):
        return TREND_DOWN, bear_hits / 5.0
    best = max(bull_hits, bear_hits) / 5.0
    return NOT_TRENDING, best


def _structure_agreement(
    row: Mapping[str, Any],
    primary: str,
    params: TrendConsolidationParams,
) -> tuple[bool, bool, float]:
    """Check 1h bias, break of structure, and an opposing change of character.

    Args:
        row: One closed 1h bar.
        primary: 4h state from ``_primary_conditions``.
        params: ``bos_lookback`` limits how old a break may be.

    Returns:
        Aligned flag, invalidated flag, and the raw structure bias.
    """
    bias = as_float(row.get("structure_bias"))
    bos_side = as_float(row.get("last_bos_side"))
    choch_side = as_float(row.get("last_choch_side"))
    bos_age = as_float(row.get("bars_since_bos"), default=1.0e9)
    choch_age = as_float(row.get("bars_since_choch"), default=1.0e9)
    if primary == TREND_UP:
        sign = 1.0
    elif primary == TREND_DOWN:
        sign = -1.0
    else:
        sign = 0.0
    choch_against = sign != 0.0 and (choch_side * sign) < 0.0 and choch_age <= float(
        params.bos_lookback
    )
    invalidated = bool(choch_against and choch_age <= bos_age)
    recent_bos = (bos_side * sign) > 0.0 and bos_age <= float(params.bos_lookback)
    bias_ok = (bias * sign) > 0.0
    aligned = bool(sign != 0.0 and bias_ok and recent_bos and not invalidated)
    return aligned, invalidated, bias


def detect_trend(
    h4: Mapping[str, Any],
    h1: Mapping[str, Any],
    params: TrendConsolidationParams | None = None,
) -> TrendReading:
    """Classify the closed 4h trend and require 1h agreement.

    Args:
        h4: Closed 4h indicator row.
        h1: Closed 1h structure row.
        params: Thresholds. The registry default is used when omitted.

    Returns:
        Trend reading. A later score cannot trade this object when the state
        is ``NOT_TRENDING`` or ``TREND_INVALIDATED``.
    """
    resolved = params if params is not None else resolve_params()
    primary, strength = _primary_conditions(h4, resolved)
    aligned, invalidated, bias = _structure_agreement(h1, primary, resolved)
    if primary == NOT_TRENDING:
        state = NOT_TRENDING
        direction = "neutral"
    elif invalidated:
        state = TREND_INVALIDATED
        direction = "neutral"
    elif not aligned:
        state = NOT_TRENDING
        direction = "neutral"
    elif primary == TREND_UP:
        state = TREND_UP
        direction = "long"
    else:
        state = TREND_DOWN
        direction = "short"
    return TrendReading(
        state=state,
        direction=direction,
        strength=float(strength),
        structural_bias=float(bias),
        last_bos_bars=as_float(h1.get("bars_since_bos"), default=1.0e9),
        last_choch_bars=as_float(h1.get("bars_since_choch"), default=1.0e9),
        swing_high=_optional_price(h1, "swing_high"),
        swing_low=_optional_price(h1, "swing_low"),
        support=_optional_price(h1, "support_price"),
        resistance=_optional_price(h1, "resistance_price"),
        aligned=aligned,
        invalidated=invalidated,
    )
