"""15M consolidation detection near a structural zone."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from agent.strategy.tcp.helpers import row_atr
from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.tcp_zones import TcpZone, price_near_zone


@dataclass(frozen=True)
class ConsolidationResult:
    """Qualified compression range adjacent to the active zone."""

    qualified: bool
    high: float
    low: float
    start_time: str | None
    end_time: str | None
    range_atr: float
    reason: str | None = None


def _candle_overlap_ratio(window: pd.DataFrame) -> float:
    overlaps: list[float] = []
    for i in range(1, len(window)):
        prev = window.iloc[i - 1]
        cur = window.iloc[i]
        overlap_high = min(float(prev["high"]), float(cur["high"]))
        overlap_low = max(float(prev["low"]), float(cur["low"]))
        overlap = max(0.0, overlap_high - overlap_low)
        span = min(
            float(prev["high"]) - float(prev["low"]),
            float(cur["high"]) - float(cur["low"]),
        )
        if span > 0.0:
            overlaps.append(overlap / span)
    if not overlaps:
        return 0.0
    return float(sum(overlaps) / len(overlaps))


def detect_consolidation(
    frame: pd.DataFrame,
    *,
    zone: TcpZone,
    atr_15m: float,
    params: TcpParams,
) -> ConsolidationResult:
    """Detect compression on the last N closed 15m bars near the zone."""
    n = params.consolidation_bars
    if len(frame) < n or atr_15m <= 0.0:
        return ConsolidationResult(
            qualified=False,
            high=0.0,
            low=0.0,
            start_time=None,
            end_time=None,
            range_atr=0.0,
            reason="insufficient_bars",
        )
    window = frame.iloc[-n:]
    mid_price = float(window["close"].iloc[-1])
    if not price_near_zone(mid_price, zone, atr_15m, params):
        return ConsolidationResult(
            qualified=False,
            high=0.0,
            low=0.0,
            start_time=None,
            end_time=None,
            range_atr=0.0,
            reason="away_from_zone",
        )
    high = float(window["high"].max())
    low = float(window["low"].min())
    range_atr = (high - low) / atr_15m
    atr_series = (
        window["atr_14"]
        if "atr_14" in window.columns
        else window["close"].diff().abs().rolling(14).mean()
    )
    atr_series = pd.to_numeric(atr_series, errors="coerce")
    baseline = float(atr_series.mean()) if atr_series.notna().any() else atr_15m
    atr_ratio = float(atr_15m / baseline) if baseline > 0.0 else 1.0
    vol_mean = float(window["volume"].mean())
    vol_base = float(frame.iloc[-max(len(frame), 40) :]["volume"].mean())
    vol_ratio = vol_mean / vol_base if vol_base > 0.0 else 1.0
    overlap = _candle_overlap_ratio(window)
    range_ok = range_atr <= params.consolidation_range_atr_max
    compress_ok = (
        atr_ratio <= params.consolidation_atr_ratio_max or overlap >= 0.35
    )
    volume_ok = vol_ratio <= params.consolidation_volume_ratio_max
    qualified = range_ok and compress_ok and volume_ok
    start = pd.Timestamp(window["time"].iloc[0])
    end = pd.Timestamp(window["time"].iloc[-1])
    return ConsolidationResult(
        qualified=qualified,
        high=high,
        low=low,
        start_time=start.isoformat(),
        end_time=end.isoformat(),
        range_atr=range_atr,
        reason=None if qualified else "compression_failed",
    )