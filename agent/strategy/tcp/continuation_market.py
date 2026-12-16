"""Impulse and pullback detection for trend-continuation setups."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from agent.strategy.tcp.contract import TcpDirection, TcpParams


@dataclass(frozen=True)
class ImpulseResult:
    detected: bool
    magnitude_atr: float = 0.0
    start_index: int = -1
    end_index: int = -1
    reason: str | None = None


@dataclass(frozen=True)
class PullbackResult:
    detected: bool
    depth_atr: float = 0.0
    reason: str | None = None


def detect_impulse(
    frame: pd.DataFrame,
    *,
    direction: str,
    atr: float,
    params: TcpParams,
    lookback: int = 24,
) -> ImpulseResult:
    """Measure directional leg before consolidation on closed 15m bars."""
    if frame.empty or len(frame) < 5 or atr <= 0:
        return ImpulseResult(False, reason="insufficient_data")
    window = frame.iloc[-min(len(frame), lookback) :]
    highs = window["high"].astype(float).to_numpy()
    lows = window["low"].astype(float).to_numpy()
    long_setup = direction == TcpDirection.LONG.value
    if long_setup:
        start_low = float(np.min(lows[: max(3, len(lows) // 3)]))
        end_high = float(np.max(highs[-max(3, len(highs) // 4) :]))
        magnitude = (end_high - start_low) / atr
        detected = magnitude >= params.impulse_min_range_atr and end_high > start_low
    else:
        start_high = float(np.max(highs[: max(3, len(highs) // 3)]))
        end_low = float(np.min(lows[-max(3, len(lows) // 4) :]))
        magnitude = (start_high - end_low) / atr
        detected = magnitude >= params.impulse_min_range_atr and end_low < start_high
    if not detected:
        return ImpulseResult(False, magnitude_atr=magnitude, reason="impulse_missing")
    return ImpulseResult(
        True,
        magnitude_atr=magnitude,
        start_index=int(len(frame) - len(window)),
        end_index=int(len(frame) - 1),
    )


def detect_pullback(
    frame: pd.DataFrame,
    *,
    direction: str,
    atr: float,
    params: TcpParams,
    impulse: ImpulseResult,
) -> PullbackResult:
    """Counter-move from impulse extreme toward entry zone."""
    if not impulse.detected or frame.empty or atr <= 0:
        return PullbackResult(False, reason="pullback_not_started")
    window = frame.iloc[-12:]
    highs = window["high"].astype(float).to_numpy()
    lows = window["low"].astype(float).to_numpy()
    closes = window["close"].astype(float).to_numpy()
    long_setup = direction == TcpDirection.LONG.value
    if long_setup:
        peak = float(np.max(highs))
        trough = float(np.min(lows[-5:]))
        depth = (peak - trough) / atr
        retrace = peak > closes[-1]
        too_deep = depth > params.pullback_max_depth_atr
    else:
        trough = float(np.min(lows))
        peak = float(np.max(highs[-5:]))
        depth = (peak - trough) / atr
        retrace = trough < closes[-1]
        too_deep = depth > params.pullback_max_depth_atr
    if too_deep:
        return PullbackResult(False, depth_atr=depth, reason="pullback_too_deep")
    if not retrace and depth < 0.15:
        return PullbackResult(False, depth_atr=depth, reason="pullback_not_started")
    return PullbackResult(True, depth_atr=depth)