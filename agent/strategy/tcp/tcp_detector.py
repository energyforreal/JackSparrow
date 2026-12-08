"""4H trend identification for TCP.

A trend is either a stacked EMA regime or chart-pattern and candlestick
evidence. Pullbacks into support or resistance often lose ADX and the EMA
stack, so named chart patterns and candlestick patterns identify that trend.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import pandas as pd

from agent.strategy.tcp.contract import TcpDirection, TcpParams
from agent.strategy.tcp.helpers import row_atr


_BULL_CHART = (
    "tl_uptrend_detected",
    "chp_bull_flag",
    "chp_asc_triangle",
    "chp_double_bottom",
    "chp_ihs_detected",
    "tl_breakout_up",
)
_BEAR_CHART = (
    "tl_downtrend_detected",
    "chp_bear_flag",
    "chp_desc_triangle",
    "chp_double_top",
    "chp_hs_detected",
    "tl_breakout_down",
)
_BULL_CANDLE = (
    "cdl_hammer",
    "cdl_inv_hammer",
    "cdl_bull_engulfing",
    "cdl_bull_harami",
    "cdl_piercing",
    "cdl_morning_star",
    "cdl_three_white_soldiers",
    "cdl_tweezer_bottom",
    "cdl_bull_kicker",
    "cdl_three_inside_up",
    "cdl_bull_marubozu",
    "cdl_dragonfly_doji",
    "cdl_abandoned_baby_bull",
)
_BEAR_CANDLE = (
    "cdl_shooting_star",
    "cdl_hanging_man",
    "cdl_bear_engulfing",
    "cdl_bear_harami",
    "cdl_dark_cloud",
    "cdl_evening_star",
    "cdl_three_black_crows",
    "cdl_tweezer_top",
    "cdl_bear_kicker",
    "cdl_three_inside_down",
    "cdl_bear_marubozu",
    "cdl_gravestone_doji",
    "cdl_abandoned_baby_bear",
)
_PATTERN_SOURCES = ("chart_pattern", "candlestick")


@dataclass(frozen=True)
class TrendResult:
    """Result of 4h trend evaluation on one closed bar."""

    valid: bool
    bias: str | None
    bar_timestamp: str | None
    invalidation: str | None = None
    source: str | None = None
    patterns: tuple[str, ...] = ()


def _num(value: object, default: float = 0.0) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if number != number:
        return default
    return number


def _ema_slope(series: pd.Series, lookback: int) -> float:
    if len(series) < lookback + 1:
        return 0.0
    tail = series.iloc[-lookback - 1 :]
    return float((tail.iloc[-1] - tail.iloc[0]) / max(lookback, 1))


def _structure_ok(row: Mapping[str, Any], direction: str) -> bool:
    bias = _num(row.get("structure_bias"))
    if direction == "long" and bias > 0.0:
        return True
    if direction == "short" and bias < 0.0:
        return True
    swing_dir = _num(row.get("last_swing_dir"))
    if direction == "long" and swing_dir > 0.0:
        return True
    if direction == "short" and swing_dir < 0.0:
        return True
    return False


def _bullish_trend(row: Mapping[str, Any], frame: pd.DataFrame, params: TcpParams) -> bool:
    close = _num(row.get("close"))
    ema20 = _num(row.get("ema_20"))
    ema50 = _num(row.get("ema_50"))
    ema200 = _num(row.get("ema_200"))
    adx = _num(row.get("adx_14"))
    if adx < params.adx_floor:
        return False
    slope = _ema_slope(frame["ema_20"], params.ema_slope_lookback)
    stacked = close > ema20 > ema50 > ema200
    if not stacked or slope <= 0.0:
        return False
    return _structure_ok(row, "long")


def _bearish_trend(row: Mapping[str, Any], frame: pd.DataFrame, params: TcpParams) -> bool:
    close = _num(row.get("close"))
    ema20 = _num(row.get("ema_20"))
    ema50 = _num(row.get("ema_50"))
    ema200 = _num(row.get("ema_200"))
    adx = _num(row.get("adx_14"))
    if adx < params.adx_floor:
        return False
    slope = _ema_slope(frame["ema_20"], params.ema_slope_lookback)
    stacked = close < ema20 < ema50 < ema200
    if not stacked or slope >= 0.0:
        return False
    return _structure_ok(row, "short")


def _hits(row: Mapping[str, Any], names: tuple[str, ...], timeframe: str) -> list[str]:
    found: list[str] = []
    for name in names:
        if _num(row.get(name)) > 0.0:
            found.append(f"{timeframe}:{name}")
    return found


def _at_support(row: Mapping[str, Any] | None) -> bool:
    if row is None:
        return False
    if _num(row.get("sr_at_support")) > 0.0:
        return True
    distance = _num(row.get("dist_to_support_atr"), default=99.0)
    if _num(row.get("support_touch_count")) > 0.0 and distance <= 1.25:
        return True
    return distance <= 0.75


def _at_resistance(row: Mapping[str, Any] | None) -> bool:
    if row is None:
        return False
    if _num(row.get("sr_at_resistance")) > 0.0:
        return True
    distance = _num(row.get("dist_to_resistance_atr"), default=99.0)
    if _num(row.get("resistance_touch_count")) > 0.0 and distance <= 1.25:
        return True
    return distance <= 0.75


def _pattern_trend(
    primary: Mapping[str, Any],
    context_rows: Mapping[str, Mapping[str, Any] | None],
) -> tuple[str | None, str, tuple[str, ...], bool, bool]:
    """Score chart patterns and candlesticks across 4h, 1h, and 15m.

    A chart pattern is enough to name the trend. A candlestick needs support,
    resistance, or agreeing swing structure so a lone candle in the middle of
    a range does not start a setup.
    """
    rows: list[tuple[str, Mapping[str, Any]]] = [("4h", primary)]
    for timeframe, row in context_rows.items():
        if row is None or timeframe == "4h":
            continue
        rows.append((timeframe, row))
    bull_chart: list[str] = []
    bear_chart: list[str] = []
    bull_candle: list[str] = []
    bear_candle: list[str] = []
    at_support = False
    at_resistance = False
    for timeframe, row in rows:
        bull_chart.extend(_hits(row, _BULL_CHART, timeframe))
        bear_chart.extend(_hits(row, _BEAR_CHART, timeframe))
        bull_candle.extend(_hits(row, _BULL_CANDLE, timeframe))
        bear_candle.extend(_hits(row, _BEAR_CANDLE, timeframe))
        if timeframe in {"4h", "1h"}:
            at_support = at_support or _at_support(row)
            at_resistance = at_resistance or _at_resistance(row)
    structure = _num(primary.get("structure_bias"))
    # Each chart pattern outweighs a single opposing candle. A 15m hanging man
    # must not cancel a 1h uptrend, triangle, and morning star.
    bull_points = (
        len(bull_chart) * 2
        + len(bull_candle)
        + (1 if at_support else 0)
        + (1 if structure > 0.05 else 0)
    )
    bear_points = (
        len(bear_chart) * 2
        + len(bear_candle)
        + (1 if at_resistance else 0)
        + (1 if structure < -0.05 else 0)
    )
    seen = tuple(bull_chart + bear_chart + bull_candle + bear_candle)
    if bull_chart or bull_candle:
        if bull_points >= 2 and bull_points > bear_points:
            source = "chart_pattern" if bull_chart else "candlestick"
            names = tuple(bull_chart + bull_candle)
            if at_support:
                names = names + ("support",)
            return "long", source, names, at_support, at_resistance
    if bear_chart or bear_candle:
        if bear_points >= 2 and bear_points > bull_points:
            source = "chart_pattern" if bear_chart else "candlestick"
            names = tuple(bear_chart + bear_candle)
            if at_resistance:
                names = names + ("resistance",)
            return "short", source, names, at_support, at_resistance
    return None, "", seen, at_support, at_resistance


def _absent_reason(
    row: Mapping[str, Any],
    params: TcpParams,
    *,
    saw_patterns: bool,
    at_level: bool,
) -> str:
    parts: list[str] = []
    if _num(row.get("adx_14")) < params.adx_floor:
        parts.append("adx_below_floor")
    if not saw_patterns:
        parts.append("no_chart_or_candle_pattern")
    elif not at_level:
        parts.append("pattern_not_at_support_or_resistance")
    return ",".join(parts) or "no_pattern_or_ema_trend"


def trend_invalidated(
    row: Mapping[str, Any],
    direction: str,
    *,
    ema_required: bool = True,
) -> str | None:
    """Return invalidation code when 4h structure breaks against the trend.

    Pattern-sourced trends survive an EMA pullback into support or resistance.
    A change of character against the setup still invalidates them.
    """
    sign = 1.0 if direction == "long" else -1.0
    choch = _num(row.get("last_choch_side")) * sign
    bos_age = _num(row.get("bars_since_bos"), default=1.0e9)
    choch_age = _num(row.get("bars_since_choch"), default=1.0e9)
    if choch < 0.0 and choch_age <= bos_age:
        return "tcp_trend_choch"
    if not ema_required:
        return None
    close = _num(row.get("close"))
    ema50 = _num(row.get("ema_50"))
    ema200 = _num(row.get("ema_200"))
    if direction == "long" and not (close > ema50 > ema200):
        return "tcp_trend_ema_lost"
    if direction == "short" and not (close < ema50 < ema200):
        return "tcp_trend_ema_lost"
    return None


def detect_4h_trend(
    frame: pd.DataFrame,
    closed_row: Mapping[str, Any],
    params: TcpParams,
    *,
    context_rows: Mapping[str, Mapping[str, Any] | None] | None = None,
) -> TrendResult:
    """Determine bullish or bearish 4H regime on the last closed 4h bar.

    EMA stack plus ADX remains the continuation path. Chart patterns and
    candlestick patterns on the closed 4h, 1h, and 15m bars identify the trend
    when price is pulling back into support or resistance.
    """
    if frame.empty or closed_row is None:
        return TrendResult(valid=False, bias=None, bar_timestamp=None)
    position = int(getattr(closed_row, "name", len(frame) - 1))
    history = frame.iloc[: position + 1]
    ts = closed_row.get("time")
    bar_ts = pd.Timestamp(ts).isoformat() if ts is not None else None
    context = context_rows or {}
    bias, source, patterns, at_support, at_resistance = _pattern_trend(closed_row, context)
    if _bullish_trend(closed_row, history, params):
        inv = trend_invalidated(closed_row, "long")
        if inv:
            return TrendResult(
                valid=False,
                bias=None,
                bar_timestamp=bar_ts,
                invalidation=inv,
                source="ema_structure",
                patterns=patterns,
            )
        return TrendResult(
            valid=True,
            bias=TcpDirection.LONG.value,
            bar_timestamp=bar_ts,
            source="ema_structure",
            patterns=patterns,
        )
    if _bearish_trend(closed_row, history, params):
        inv = trend_invalidated(closed_row, "short")
        if inv:
            return TrendResult(
                valid=False,
                bias=None,
                bar_timestamp=bar_ts,
                invalidation=inv,
                source="ema_structure",
                patterns=patterns,
            )
        return TrendResult(
            valid=True,
            bias=TcpDirection.SHORT.value,
            bar_timestamp=bar_ts,
            source="ema_structure",
            patterns=patterns,
        )
    if bias in {"long", "short"} and source in _PATTERN_SOURCES:
        inv = trend_invalidated(closed_row, bias, ema_required=False)
        if inv:
            return TrendResult(
                valid=False,
                bias=None,
                bar_timestamp=bar_ts,
                invalidation=inv,
                source=source,
                patterns=patterns,
            )
        direction = TcpDirection.LONG.value if bias == "long" else TcpDirection.SHORT.value
        return TrendResult(
            valid=True,
            bias=direction,
            bar_timestamp=bar_ts,
            source=source,
            patterns=patterns,
        )
    _ = row_atr(closed_row)
    reason = _absent_reason(
        closed_row,
        params,
        saw_patterns=bool(patterns),
        at_level=at_support or at_resistance,
    )
    if reason == "no_pattern_or_ema_trend" and patterns:
        reason = "pattern_bias_tied"
    return TrendResult(
        valid=False,
        bias=None,
        bar_timestamp=bar_ts,
        invalidation=reason,
        patterns=patterns,
    )