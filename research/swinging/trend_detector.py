"""4h trend and 1h structure gate for the trend-consolidation study.

The detector reads closed-bar indicator columns. It does not look at a
forming candle and it does not place an order.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping

from feature_store.transformer_btcusd.structure import _SR_DELTA_ATR
from research.swinging.trend_consolidation_params import (
    TrendConsolidationParams,
    resolve_params,
)

TREND_UP = "TREND_UP"
TREND_DOWN = "TREND_DOWN"
NOT_TRENDING = "NOT_TRENDING"
TREND_INVALIDATED = "TREND_INVALIDATED"

_H4_FLAGS = ("ema_stack", "close_vs_ema20", "slope", "adx", "di")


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
        level_atr: ATR used to turn support or resistance into a zone.
        persistence: ``intact`` when an established trend is still valid.
            A failure code names why persistence ended. Empty on a fresh
            qualification reading.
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
    level_atr: float | None = None
    persistence: str = ""


def _optional_price(row: Mapping[str, Any], name: str) -> float | None:
    if name not in row or row.get(name) is None:
        return None
    value = as_float(row.get(name), default=float("nan"))
    if value != value or value <= 0.0:
        return None
    return value


def _side_flags(
    row: Mapping[str, Any],
    params: TrendConsolidationParams,
) -> tuple[dict[str, bool], dict[str, bool]]:
    """Name the five 4h conditions on the long and short sides.

    Args:
        row: One closed 4h bar.
        params: Thresholds. ``adx_min`` is the trend floor.

    Returns:
        Long flags, then short flags, in ``_H4_FLAGS`` order.
    """
    close = as_float(row.get("close"))
    ema20 = as_float(row.get("ema_20"))
    ema50 = as_float(row.get("ema_50"))
    ema200 = as_float(row.get("ema_200"))
    slope = as_float(row.get("ema_20_slope"))
    adx = as_float(row.get("adx_14"))
    plus_di = as_float(row.get("plus_di"))
    minus_di = as_float(row.get("minus_di"))
    bullish = {
        "ema_stack": ema20 > ema50 > ema200,
        "close_vs_ema20": close > ema20,
        "slope": slope > 0.0,
        "adx": adx >= params.adx_min,
        "di": plus_di > minus_di,
    }
    bearish = {
        "ema_stack": ema20 < ema50 < ema200,
        "close_vs_ema20": close < ema20,
        "slope": slope < 0.0,
        "adx": adx >= params.adx_min,
        "di": minus_di > plus_di,
    }
    return bullish, bearish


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
    bullish, bearish = _side_flags(row, params)
    bull_hits = sum(1 for item in bullish.values() if item)
    bear_hits = sum(1 for item in bearish.values() if item)
    if all(bullish.values()):
        return TREND_UP, bull_hits / 5.0
    if all(bearish.values()):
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
        level_atr=_level_atr(h1),
    )


def _level_atr(row: Mapping[str, Any]) -> float | None:
    """Return a positive ATR from a closed structure bar."""
    for name in ("atr_14", "atr"):
        value = as_float(row.get(name), default=float("nan"))
        if value == value and value > 0.0:
            return value
    return None


def band_half(level_atr: float | None) -> float:
    """Return the half-width of a support or resistance zone.

    Args:
        level_atr: ATR of the bar that owns the structural price.

    Returns:
        Half an ATR, or zero when the ATR is missing. A missing ATR keeps
        the boundary on the structural price.
    """
    if level_atr is None or level_atr <= 0.0:
        return 0.0
    return float(_SR_DELTA_ATR) * float(level_atr)


def invalidation_boundary(reading: TrendReading) -> float | None:
    """Return the price that ends an established trend.

    The chart draws a band of half an ATR around support or resistance.
    The boundary is the far edge of that band. The midpoint is inside the
    zone and is not, by itself, a break.

    Args:
        reading: Trend whose direction and frozen level define the zone.

    Returns:
        Floor for a long, ceiling for a short, or ``None`` when the side
        has no structural price.
    """
    half = band_half(reading.level_atr)
    if reading.direction == "long" and reading.support is not None:
        return float(reading.support) - half
    if reading.direction == "short" and reading.resistance is not None:
        return float(reading.resistance) + half
    return None


def close_beyond_boundary(reading: TrendReading, close: float) -> bool:
    """Return whether a close has left the structural zone.

    Args:
        reading: Established trend. Its frozen level is the reference.
        close: Closed-bar price.

    Returns:
        True when the close is through the far edge of the zone.
    """
    edge = invalidation_boundary(reading)
    if edge is None or close <= 0.0:
        return False
    if reading.direction == "long":
        return close < edge
    if reading.direction == "short":
        return close > edge
    return False


def _ema_stack_reversed(row: Mapping[str, Any], direction: str) -> bool:
    """Return whether the 4h EMA stack has flipped against ``direction``."""
    ema20 = as_float(row.get("ema_20"), default=float("nan"))
    ema50 = as_float(row.get("ema_50"), default=float("nan"))
    ema200 = as_float(row.get("ema_200"), default=float("nan"))
    if not all(value == value and value > 0.0 for value in (ema20, ema50, ema200)):
        return False
    if direction == "long":
        return ema20 < ema50 < ema200
    return ema20 > ema50 > ema200


def trend_persists(
    established: TrendReading,
    h4: Mapping[str, Any],
    h1: Mapping[str, Any],
    params: TrendConsolidationParams | None = None,
) -> TrendReading:
    """Keep an established trend through a consolidation pause.

    Initial qualification still requires every 4h flag and 1h alignment.
    Persistence does not repeat that test. ADX, slope, and a stale break
    of structure may lapse while the setup remains open. The setup ends
    when an opposing change of character is in force, the EMA stack has
    reversed, or the 1h close is through the frozen zone edge.

    Args:
        established: Reading stored when the setup was qualified. Its
            support, resistance, and ATR stay the structural reference.
        h4: Later closed 4h bar.
        h1: Later closed 1h bar.
        params: ``bos_lookback`` limits an opposing change of character.

    Returns:
        Reading in the original direction with ``persistence`` of
        ``intact``, or ``TREND_INVALIDATED`` with a persistence code.
    """
    resolved = params if params is not None else resolve_params()
    direction = established.direction
    if direction not in ("long", "short"):
        return replace(established, state=NOT_TRENDING, persistence="not_established")
    primary = TREND_UP if direction == "long" else TREND_DOWN
    _aligned, invalidated, bias = _structure_agreement(h1, primary, resolved)
    bullish, bearish = _side_flags(h4, resolved)
    flags = bullish if direction == "long" else bearish
    strength = sum(1 for item in flags.values() if item) / 5.0
    reason = ""
    if invalidated:
        reason = "opposing_choch"
    elif _ema_stack_reversed(h4, direction):
        reason = "ema_reversed"
    elif close_beyond_boundary(established, as_float(h1.get("close"), default=float("nan"))):
        reason = "structural_break"
    shared = {
        "strength": float(strength),
        "structural_bias": float(bias),
        "last_bos_bars": as_float(h1.get("bars_since_bos"), default=1.0e9),
        "last_choch_bars": as_float(h1.get("bars_since_choch"), default=1.0e9),
    }
    if reason:
        return replace(
            established,
            state=TREND_INVALIDATED,
            direction=direction,
            aligned=False,
            invalidated=True,
            persistence=reason,
            **shared,
        )
    return replace(
        established,
        state=primary,
        direction=direction,
        aligned=True,
        invalidated=False,
        persistence="intact",
        **shared,
    )


def _h1_miss_codes(
    row: Mapping[str, Any],
    primary: str,
    params: TrendConsolidationParams,
) -> list[str]:
    """Name the 1h checks that keep structure from agreeing with ``primary``.

    The comparisons match ``_structure_agreement``. A missing 4h trend is
    reported as ``no_4h_trend`` because 1h alignment is undefined until a
    side exists.

    Args:
        row: One closed 1h bar.
        primary: 4h state from ``_primary_conditions``.
        params: ``bos_lookback`` limits how old a break may be.

    Returns:
        Miss codes. Empty when the bar would align with ``primary``.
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
        return ["no_4h_trend"]
    misses: list[str] = []
    if (bias * sign) <= 0.0:
        misses.append("bias")
    if (bos_side * sign) <= 0.0:
        misses.append("bos_side")
    elif bos_age > float(params.bos_lookback):
        misses.append("bos_age")
    choch_against = (choch_side * sign) < 0.0 and choch_age <= float(params.bos_lookback)
    invalidated = bool(choch_against and choch_age <= bos_age)
    if invalidated:
        misses.append("choch")
    return misses


def _candidate_primary(bull_hits: int, bear_hits: int) -> str:
    """Return the 4h side used to ask whether 1h would align if 4h were complete."""
    if bull_hits <= 0 and bear_hits <= 0:
        return NOT_TRENDING
    if bull_hits >= bear_hits:
        return TREND_UP
    return TREND_DOWN


def explain_trend(
    h4: Mapping[str, Any],
    h1: Mapping[str, Any],
    params: TrendConsolidationParams | None = None,
) -> dict[str, Any]:
    """Explain why the closed 4h and 1h bars do or do not form a trend.

    Args:
        h4: Closed 4h indicator row.
        h1: Closed 1h structure row.
        params: Thresholds. The registry default is used when omitted.

    Returns:
        Compact diagnostic. ``aligned`` matches ``detect_trend``. ``h4_misses``
        names failed flags on the leading side. ``h1_misses_if_4h`` applies
        the 1h checks as if that side had already qualified.
    """
    resolved = params if params is not None else resolve_params()
    reading = detect_trend(h4, h1, resolved)
    bullish, bearish = _side_flags(h4, resolved)
    bull_hits = sum(1 for item in bullish.values() if item)
    bear_hits = sum(1 for item in bearish.values() if item)
    primary, _strength = _primary_conditions(h4, resolved)
    if primary == TREND_UP:
        flags = bullish
        side = "long"
    elif primary == TREND_DOWN:
        flags = bearish
        side = "short"
    elif bull_hits >= bear_hits:
        flags = bullish
        side = "long"
    else:
        flags = bearish
        side = "short"
    h4_misses = [name for name in _H4_FLAGS if not flags[name]]
    candidate = _candidate_primary(bull_hits, bear_hits)
    if candidate == NOT_TRENDING:
        h1_if = ["no_4h_side"]
    else:
        h1_if = _h1_miss_codes(h1, candidate, resolved)
    if reading.state == TREND_INVALIDATED:
        invalidation = ["trend_invalidated"]
    elif reading.state == NOT_TRENDING:
        invalidation = ["not_trending"]
    else:
        invalidation = []
    return {
        "trend_state": reading.state,
        "direction": reading.direction,
        "aligned": reading.aligned,
        "invalidated": reading.invalidated,
        "strength": round(float(reading.strength), 4),
        "structural_bias": float(reading.structural_bias),
        "last_bos_bars": float(reading.last_bos_bars),
        "last_choch_bars": float(reading.last_choch_bars),
        "h4_side": side,
        "h4_flags": {name: bool(flags[name]) for name in _H4_FLAGS},
        "h4_misses": h4_misses,
        "h1_misses": _h1_miss_codes(h1, primary, resolved),
        "h1_misses_if_4h": h1_if,
        "invalidation": invalidation,
    }


def format_trend_diag(diag: Mapping[str, Any]) -> str:
    """Return a single audit token that fits the live markdown extra budget.

    Args:
        diag: Payload from ``explain_trend``.

    Returns:
        One short ``key=value`` string. Nested flags stay in the structured log.
    """
    h4 = ",".join(str(item) for item in (diag.get("h4_misses") or [])) or "none"
    h1 = ",".join(str(item) for item in (diag.get("h1_misses") or [])) or "none"
    h1_if = ",".join(str(item) for item in (diag.get("h1_misses_if_4h") or [])) or "none"
    try:
        strength = float(diag.get("strength") or 0.0)
    except (TypeError, ValueError):
        strength = 0.0
    text = (
        f"state={diag.get('trend_state')} str={strength:.2f} "
        f"aligned={int(bool(diag.get('aligned')))} "
        f"h4_miss={h4} h1_miss={h1} h1_if_4h={h1_if} "
        f"bos={diag.get('last_bos_bars')} bias={diag.get('structural_bias')}"
    )
    return text[:117]
