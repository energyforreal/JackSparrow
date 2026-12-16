"""4H context and permitted direction for TCP (tcp-v2 price-action)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import pandas as pd

from agent.strategy.tcp.chart_pattern_detector import (
    detect_chart_pattern_candidates,
    detect_primary_chart_pattern,
    select_primary_pattern,
)
from agent.strategy.tcp.contract import PatternHit, TcpDirection, TcpParams
from agent.strategy.tcp.helpers import row_atr

_CONTEXT_BULL = (
    "tl_uptrend_detected",
    "tl_breakout_up",
)
_CONTEXT_BEAR = (
    "tl_downtrend_detected",
    "tl_breakout_down",
)
_ROW_PATTERN_COLS = (
    "chp_bull_flag",
    "chp_bear_flag",
    "chp_asc_triangle",
    "chp_desc_triangle",
    "chp_sym_triangle",
    "chp_double_bottom",
    "chp_double_top",
    "chp_ihs_detected",
    "chp_hs_detected",
)


@dataclass(frozen=True)
class TrendResult:
    """Result of 4h trend evaluation on one closed bar."""

    valid: bool
    bias: str | None
    bar_timestamp: str | None
    invalidation: str | None = None
    source: str | None = None
    patterns: tuple[str, ...] = ()
    continuation_ema_aligned: bool = False
    primary_pattern: PatternHit | None = None
    trend_class: str | None = None
    location_bias: str | None = None
    structure_conflict: bool = False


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


def _ema_stack_aligned(row: Mapping[str, Any], frame: pd.DataFrame, params: TcpParams, side: str) -> bool:
    """EMA continuation tag only; does not qualify a setup by itself."""
    close = _num(row.get("close"))
    ema20 = _num(row.get("ema_20"))
    ema50 = _num(row.get("ema_50"))
    ema200 = _num(row.get("ema_200"))
    adx = _num(row.get("adx_14"))
    if adx < params.adx_floor:
        return False
    slope = _ema_slope(frame["ema_20"], params.ema_slope_lookback)
    if side == "long":
        return close > ema20 > ema50 > ema200 and slope > 0.0
    return close < ema20 < ema50 < ema200 and slope < 0.0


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


def _location_bias(
    row_4h: Mapping[str, Any],
    row_1h: Mapping[str, Any] | None,
) -> str:
    if _at_support(row_1h) or _at_support(row_4h):
        return "at_support"
    if _at_resistance(row_1h) or _at_resistance(row_4h):
        return "at_resistance"
    return "none"


def classify_structure(
    row_4h: Mapping[str, Any],
    row_1h: Mapping[str, Any] | None,
) -> tuple[str, bool]:
    """Return trend class and whether 4h/1h biases conflict."""
    b4 = _num(row_4h.get("structure_bias"))
    b1 = _num(row_1h.get("structure_bias")) if row_1h is not None else 0.0
    conflict = b4 * b1 < 0.0 and abs(b4) > 0.12 and abs(b1) > 0.12
    if conflict:
        return "conflict", True
    if b4 > 0.05:
        return "uptrend", False
    if b4 < -0.05:
        return "downtrend", False
    return "unestablished", False


def structure_allows_continuation(
    trend_class: str,
    location: str,
    direction: str,
) -> bool:
    """Trend continuation permission; S/R alone does not manufacture trend."""
    if trend_class == "conflict":
        return False
    if direction == TcpDirection.LONG.value:
        if trend_class == "uptrend":
            return True
        return trend_class == "unestablished" and location == "at_support"
    if direction == TcpDirection.SHORT.value:
        if trend_class == "downtrend":
            return True
        return trend_class == "unestablished" and location == "at_resistance"
    return False


def pattern_hit_from_row(row: Mapping[str, Any], timeframe: str) -> PatternHit | None:
    """Lightweight pattern hit from precomputed feature columns (tests / warm paths)."""
    close = _num(row.get("close"))
    high = _num(row.get("high"), close)
    low = _num(row.get("low"), close)
    ts = row.get("time")
    end_ts = pd.Timestamp(ts).isoformat() if ts is not None else None
    mapping = {
        "chp_bull_flag": TcpDirection.LONG.value,
        "chp_asc_triangle": TcpDirection.LONG.value,
        "chp_double_bottom": TcpDirection.LONG.value,
        "chp_ihs_detected": TcpDirection.LONG.value,
        "chp_bear_flag": TcpDirection.SHORT.value,
        "chp_desc_triangle": TcpDirection.SHORT.value,
        "chp_double_top": TcpDirection.SHORT.value,
        "chp_hs_detected": TcpDirection.SHORT.value,
        "chp_sym_triangle": "NEUTRAL",
    }
    for col, direction in mapping.items():
        if _num(row.get(col)) <= 0.0:
            continue
        if direction == "NEUTRAL":
            bias = _num(row.get("structure_bias"))
            if bias >= 0:
                direction = TcpDirection.LONG.value
            else:
                direction = TcpDirection.SHORT.value
        return PatternHit(
            name=col,
            direction=direction,
            timeframe=timeframe,
            start_time=end_ts,
            end_time=end_ts,
            boundary_high=high,
            boundary_low=low,
            quality=0.6,
            invalidation_price=low if direction == TcpDirection.LONG.value else high,
        )
    return None


def _resolve_primary_pattern(
    closed_row: Mapping[str, Any],
    context_rows: Mapping[str, Mapping[str, Any] | None],
    context_frames: Mapping[str, pd.DataFrame] | None,
) -> PatternHit | None:
    frames = context_frames or {}
    row_15 = context_rows.get("15m")
    frame_15 = frames.get("15m")
    bias = str(closed_row.get("structure_bias") or "")
    setup_dir = TcpDirection.LONG.value if float(bias or 0) > 0 else (
        TcpDirection.SHORT.value if float(bias or 0) < 0 else None
    )
    if frame_15 is not None and not frame_15.empty and row_15 is not None:
        cands = detect_chart_pattern_candidates(frame_15, row_15, timeframe="15m")
        hit = select_primary_pattern(cands, setup_direction=setup_dir)
        if hit is not None:
            return hit
    row_1h = context_rows.get("1h")
    frame_1h = frames.get("1h")
    if frame_1h is not None and not frame_1h.empty and row_1h is not None:
        cands = detect_chart_pattern_candidates(
            frame_1h, row_1h, timeframe="1h", lookback_bars=30
        )
        hit = select_primary_pattern(cands, setup_direction=setup_dir)
        if hit is not None:
            return hit
    if row_15 is not None:
        hit = pattern_hit_from_row(row_15, "15m")
        if hit is not None:
            return hit
    if row_1h is not None:
        hit = pattern_hit_from_row(row_1h, "1h")
        if hit is not None:
            return hit
    return pattern_hit_from_row(closed_row, "4h")


def trend_invalidated(
    row: Mapping[str, Any],
    direction: str,
    *,
    ema_required: bool = False,
) -> str | None:
    """Return invalidation when 4h structure breaks against the trend."""
    sign = 1.0 if direction == "long" else -1.0
    if direction in {TcpDirection.LONG.value, TcpDirection.SHORT.value}:
        sign = 1.0 if direction == TcpDirection.LONG.value else -1.0
    choch = _num(row.get("last_choch_side")) * sign
    bos_age = _num(row.get("bars_since_bos"), default=1.0e9)
    choch_age = _num(row.get("bars_since_choch"), default=1.0e9)
    if choch < 0.0 and choch_age <= bos_age:
        return "tcp_trend_choch"
    if ema_required:
        close = _num(row.get("close"))
        ema50 = _num(row.get("ema_50"))
        ema200 = _num(row.get("ema_200"))
        long_ok = close > ema50 > ema200
        short_ok = close < ema50 < ema200
        if direction in {"long", TcpDirection.LONG.value} and not long_ok:
            return "tcp_trend_ema_lost"
        if direction in {"short", TcpDirection.SHORT.value} and not short_ok:
            return "tcp_trend_ema_lost"
    return None


def detect_4h_trend(
    frame: pd.DataFrame,
    closed_row: Mapping[str, Any],
    params: TcpParams,
    *,
    context_rows: Mapping[str, Mapping[str, Any] | None] | None = None,
    context_frames: Mapping[str, pd.DataFrame] | None = None,
) -> TrendResult:
    """Permitted direction from structure; setup requires a primary chart pattern."""
    if frame.empty or closed_row is None:
        return TrendResult(valid=False, bias=None, bar_timestamp=None)
    position = int(getattr(closed_row, "name", len(frame) - 1))
    history = frame.iloc[: position + 1]
    ts = closed_row.get("time")
    bar_ts = pd.Timestamp(ts).isoformat() if ts is not None else None
    context = context_rows or {}
    row_1h = context.get("1h")
    context_labels = _hits(closed_row, _CONTEXT_BULL + _CONTEXT_BEAR, "4h")
    for timeframe, row in context.items():
        if row is None:
            continue
        context_labels = context_labels + _hits(row, _CONTEXT_BULL + _CONTEXT_BEAR, timeframe)
    primary = _resolve_primary_pattern(closed_row, context, context_frames)
    cont_long = _ema_stack_aligned(closed_row, history, params, "long")
    cont_short = _ema_stack_aligned(closed_row, history, params, "short")
    if primary is None:
        _ = row_atr(closed_row)
        return TrendResult(
            valid=False,
            bias=None,
            bar_timestamp=bar_ts,
            invalidation="no_primary_chart_pattern",
            patterns=tuple(context_labels),
        )
    bias = (
        TcpDirection.LONG.value
        if primary.direction == TcpDirection.LONG.value
        else TcpDirection.SHORT.value
    )
    inv_dir = "long" if bias == TcpDirection.LONG.value else "short"
    inv = trend_invalidated(closed_row, inv_dir, ema_required=False)
    if inv:
        return TrendResult(
            valid=False,
            bias=None,
            bar_timestamp=bar_ts,
            invalidation=inv,
            source="chart_pattern",
            patterns=(f"{primary.timeframe}:{primary.name}",) + tuple(context_labels),
            primary_pattern=primary,
        )
    trend_class, structure_conflict = classify_structure(closed_row, row_1h)
    location = _location_bias(closed_row, row_1h)
    if structure_conflict:
        return TrendResult(
            valid=False,
            bias=None,
            bar_timestamp=bar_ts,
            invalidation="tcp_structure_conflict",
            patterns=(f"{primary.timeframe}:{primary.name}",),
            primary_pattern=primary,
            trend_class=trend_class,
            location_bias=location,
            structure_conflict=True,
        )
    if not structure_allows_continuation(trend_class, location, bias):
        return TrendResult(
            valid=False,
            bias=None,
            bar_timestamp=bar_ts,
            invalidation="pattern_opposes_structure",
            patterns=(f"{primary.timeframe}:{primary.name}",),
            primary_pattern=primary,
            trend_class=trend_class,
            location_bias=location,
        )
    ema_aligned = cont_long if bias == TcpDirection.LONG.value else cont_short
    names = (f"{primary.timeframe}:{primary.name}",) + tuple(context_labels)
    return TrendResult(
        valid=True,
        bias=bias,
        bar_timestamp=bar_ts,
        source="chart_pattern",
        patterns=names,
        continuation_ema_aligned=ema_aligned,
        primary_pattern=primary,
        trend_class=trend_class,
        location_bias=location,
        structure_conflict=False,
    )