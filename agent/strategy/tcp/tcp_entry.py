"""TCP entry triggers: 5m breakout and in-consolidation (15m) modes."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from agent.strategy.tcp.contract import TcpDirection, TcpParams
from agent.strategy.tcp.tcp_zones import TcpZone, price_near_zone


@dataclass(frozen=True)
class BreakoutResult:
    """Breakout evaluation on one closed 5m bar."""

    qualified: bool
    boundary: float
    close: float
    volume_ratio: float
    extension_atr: float
    bar_timestamp: str | None
    reason: str | None = None


def evaluate_breakout(
    bar: pd.Series,
    *,
    direction: str,
    consolidation_high: float,
    consolidation_low: float,
    atr_5m: float,
    params: TcpParams,
    volume_baseline: float,
) -> BreakoutResult:
    """Require close beyond consolidation boundary plus buffer (no wick-only)."""
    close = float(bar["close"])
    ts = pd.Timestamp(bar["time"]).isoformat()
    buffer = params.breakout_buffer_atr * atr_5m
    vol = float(bar.get("volume") or 0.0)
    vol_ratio = vol / volume_baseline if volume_baseline > 0.0 else 1.0
    if direction == TcpDirection.LONG.value:
        boundary = consolidation_high + buffer
        extension = close - boundary
        qualified = close > boundary
    else:
        boundary = consolidation_low - buffer
        extension = boundary - close
        qualified = close < boundary
    extension_atr = abs(extension) / atr_5m if atr_5m > 0.0 else 0.0
    if not qualified:
        return BreakoutResult(
            qualified=False,
            boundary=boundary,
            close=close,
            volume_ratio=vol_ratio,
            extension_atr=extension_atr,
            bar_timestamp=ts,
            reason="close_inside_range",
        )
    if extension_atr < params.breakout_min_strength_atr:
        return BreakoutResult(
            qualified=False,
            boundary=boundary,
            close=close,
            volume_ratio=vol_ratio,
            extension_atr=extension_atr,
            bar_timestamp=ts,
            reason="breakout_too_weak",
        )
    if extension_atr > params.breakout_max_extension_atr:
        return BreakoutResult(
            qualified=False,
            boundary=boundary,
            close=close,
            volume_ratio=vol_ratio,
            extension_atr=extension_atr,
            bar_timestamp=ts,
            reason="breakout_extended",
        )
    return BreakoutResult(
        qualified=True,
        boundary=boundary,
        close=close,
        volume_ratio=vol_ratio,
        extension_atr=extension_atr,
        bar_timestamp=ts,
    )


@dataclass(frozen=True)
class ConsolidationEntryResult:
    """In-range entry evaluation on one closed 15m bar."""

    qualified: bool
    entry_price: float
    bar_timestamp: str | None
    reason: str | None = None


def evaluate_consolidation_entry(
    bar: pd.Series,
    *,
    direction: str,
    zone: TcpZone,
    consolidation_high: float,
    consolidation_low: float,
    atr_15m: float,
    params: TcpParams,
) -> ConsolidationEntryResult:
    """Enter on last closed 15m close inside the compression range near the zone."""
    close = float(bar["close"])
    ts = pd.Timestamp(bar["time"]).isoformat()
    if consolidation_high <= consolidation_low:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="invalid_range",
        )
    if close < consolidation_low:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="below_consolidation_low",
        )
    if close > consolidation_high:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="above_consolidation_high",
        )
    if atr_15m <= 0.0:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="invalid_atr",
        )
    if not price_near_zone(close, zone, atr_15m, params):
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="away_from_zone",
        )
    if direction == TcpDirection.LONG.value and close < consolidation_low:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="long_close_below_range",
        )
    if direction == TcpDirection.SHORT.value and close > consolidation_high:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="short_close_above_range",
        )
    return ConsolidationEntryResult(
        qualified=True,
        entry_price=close,
        bar_timestamp=ts,
    )