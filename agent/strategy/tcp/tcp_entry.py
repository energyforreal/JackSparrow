"""TCP entry triggers: 5m breakout and in-consolidation (15m) modes."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from agent.strategy.tcp.contract import TcpDirection, TcpParams
from agent.strategy.tcp.tcp_zones import TcpZone, bar_reaches_zone, hourly_zone_touched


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
    """Enter when the closed 15m candle tags the zone and the close holds it.

    A wick into 1h support counts. The close may sit back inside the 15m
    range, including slightly under the pattern low, as long as it holds the
    support zone.
    """
    close = float(bar["close"])
    low = float(bar.get("low", close))
    high = float(bar.get("high", close))
    ts = pd.Timestamp(bar["time"]).isoformat()
    if consolidation_high <= consolidation_low:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="invalid_range",
        )
    if atr_15m <= 0.0:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="invalid_atr",
        )
    reached = bar_reaches_zone(
        low=low,
        high=high,
        close=close,
        zone=zone,
        atr=atr_15m,
        params=params,
    )
    if close < zone.low and not reached:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="below_consolidation_low" if close < consolidation_low else "below_zone",
        )
    if close < consolidation_low and close < zone.low:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="below_consolidation_low",
        )
    if close > consolidation_high and not reached:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="above_consolidation_high",
        )
    if not reached:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=close,
            bar_timestamp=ts,
            reason="away_from_zone",
        )
    return ConsolidationEntryResult(
        qualified=True,
        entry_price=close,
        bar_timestamp=ts,
    )


def latest_consolidation_entry(
    frame: pd.DataFrame,
    *,
    direction: str,
    zones: list[TcpZone],
    saved_zone: TcpZone | None,
    consolidation_high: float,
    consolidation_low: float,
    atr_15m: float,
    params: TcpParams,
    since: str | None,
) -> ConsolidationEntryResult:
    """Most recent 15m bar since consolidation that tagged support or resistance.

    The active zone id changes as the pattern low moves, so a later bar can
    hide an earlier 1h-support touch. A touch still counts while price has
    not run more than the breakout extension past it or closed through it.
    """
    if frame.empty or saved_zone is None:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=0.0,
            bar_timestamp=None,
            reason="zone_missing",
        )
    window = frame
    if since:
        opened = pd.to_datetime(frame["time"], utc=True)
        start = pd.Timestamp(since)
        if start.tzinfo is None:
            start = start.tz_localize("UTC")
        else:
            start = start.tz_convert("UTC")
        subset = frame.loc[opened >= start]
        if not subset.empty:
            window = subset
    best: ConsolidationEntryResult | None = None
    last_result: ConsolidationEntryResult | None = None
    for _, bar in window.iterrows():
        low = float(bar["low"])
        high = float(bar["high"])
        close = float(bar["close"])
        touched = hourly_zone_touched(
            zones,
            direction=direction,
            low=low,
            high=high,
            close=close,
            atr=atr_15m,
            params=params,
        )
        zone = touched or saved_zone
        result = evaluate_consolidation_entry(
            bar,
            direction=direction,
            zone=zone,
            consolidation_high=consolidation_high,
            consolidation_low=consolidation_low,
            atr_15m=atr_15m,
            params=params,
        )
        last_result = result
        if result.qualified:
            best = result
    if last_result is not None and last_result.reason == "below_consolidation_low":
        return last_result
    if best is None:
        return last_result or ConsolidationEntryResult(
            qualified=False,
            entry_price=0.0,
            bar_timestamp=None,
            reason="away_from_zone",
        )
    latest_close = float(window.iloc[-1]["close"])
    room = params.breakout_max_extension_atr * atr_15m
    if direction == TcpDirection.LONG.value and latest_close > best.entry_price + room:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=latest_close,
            bar_timestamp=best.bar_timestamp,
            reason="touch_extended",
        )
    if direction == TcpDirection.SHORT.value and latest_close < best.entry_price - room:
        return ConsolidationEntryResult(
            qualified=False,
            entry_price=latest_close,
            bar_timestamp=best.bar_timestamp,
            reason="touch_extended",
        )
    return best