"""TCP entry triggers: closed 5m breakout (optional retest branch)."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from agent.strategy.tcp.contract import TcpDirection, TcpParams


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
    min_vol = float(getattr(params, "breakout_min_volume_ratio", 0.0) or 0.0)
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
    if min_vol > 0.0 and vol_ratio < min_vol:
        return BreakoutResult(
            qualified=False,
            boundary=boundary,
            close=close,
            volume_ratio=vol_ratio,
            extension_atr=extension_atr,
            bar_timestamp=ts,
            reason="breakout_volume_low",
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
class RetestResult:
    """Pullback to breakout boundary after initial breakout."""

    qualified: bool
    entry_price: float
    bar_timestamp: str | None
    reason: str | None = None


def evaluate_retest(
    bar: pd.Series,
    *,
    direction: str,
    breakout_boundary: float,
    atr_5m: float,
    params: TcpParams,
) -> RetestResult:
    """Confirm retest: tag boundary zone and close back in breakout direction."""
    close = float(bar["close"])
    low = float(bar.get("low", close))
    high = float(bar.get("high", close))
    ts = pd.Timestamp(bar["time"]).isoformat()
    tolerance = params.breakout_buffer_atr * atr_5m
    if direction == TcpDirection.LONG.value:
        touched = low <= breakout_boundary + tolerance
        held = close > breakout_boundary
        qualified = touched and held
    else:
        touched = high >= breakout_boundary - tolerance
        held = close < breakout_boundary
        qualified = touched and held
    if not qualified:
        reason = "retest_not_touched" if not touched else "retest_close_failed"
        return RetestResult(False, close, ts, reason=reason)
    return RetestResult(True, close, ts)