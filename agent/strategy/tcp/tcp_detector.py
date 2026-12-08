"""4H trend identification for TCP."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import pandas as pd

from agent.strategy.tcp.contract import TcpDirection, TcpParams
from agent.strategy.tcp.helpers import row_atr


@dataclass(frozen=True)
class TrendResult:
    """Result of 4h trend evaluation on one closed bar."""

    valid: bool
    bias: str | None
    bar_timestamp: str | None
    invalidation: str | None = None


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


def trend_invalidated(row: Mapping[str, Any], direction: str) -> str | None:
    """Return invalidation code when 4h structure breaks against the trend."""
    sign = 1.0 if direction == "long" else -1.0
    choch = _num(row.get("last_choch_side")) * sign
    bos_age = _num(row.get("bars_since_bos"), default=1.0e9)
    choch_age = _num(row.get("bars_since_choch"), default=1.0e9)
    if choch < 0.0 and choch_age <= bos_age:
        return "tcp_trend_choch"
    close = _num(row.get("close"))
    ema20 = _num(row.get("ema_20"))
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
) -> TrendResult:
    """Determine bullish or bearish 4H regime on the last closed 4h bar."""
    if frame.empty or closed_row is None:
        return TrendResult(valid=False, bias=None, bar_timestamp=None)
    position = int(getattr(closed_row, "name", len(frame) - 1))
    history = frame.iloc[: position + 1]
    ts = closed_row.get("time")
    bar_ts = pd.Timestamp(ts).isoformat() if ts is not None else None
    if _bullish_trend(closed_row, history, params):
        inv = trend_invalidated(closed_row, "long")
        if inv:
            return TrendResult(valid=False, bias=None, bar_timestamp=bar_ts, invalidation=inv)
        return TrendResult(
            valid=True,
            bias=TcpDirection.LONG.value,
            bar_timestamp=bar_ts,
        )
    if _bearish_trend(closed_row, history, params):
        inv = trend_invalidated(closed_row, "short")
        if inv:
            return TrendResult(valid=False, bias=None, bar_timestamp=bar_ts, invalidation=inv)
        return TrendResult(
            valid=True,
            bias=TcpDirection.SHORT.value,
            bar_timestamp=bar_ts,
        )
    _ = row_atr(closed_row)
    return TrendResult(valid=False, bias=None, bar_timestamp=bar_ts)