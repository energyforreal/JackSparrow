"""Confirmed swing pivots for TCP pattern geometry."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from agent.strategy.tcp.tcp_zones import (
    _confirmed_pivot_highs,
    _confirmed_pivot_lows,
)


@dataclass(frozen=True)
class SwingPivot:
    """One confirmed swing high or low."""

    index: int
    price: float
    kind: str


def swing_pivots(frame: pd.DataFrame, *, lookback: int = 3) -> tuple[list[SwingPivot], list[SwingPivot]]:
    """Return confirmed swing lows and highs on ``frame``."""
    if frame.empty:
        return [], []
    low_arr = frame["low"].to_numpy(dtype=np.float64)
    high_arr = frame["high"].to_numpy(dtype=np.float64)
    k = max(2, int(lookback))
    lows = [
        SwingPivot(index=idx, price=price, kind="low")
        for idx, price in _confirmed_pivot_lows(low_arr, k)
    ]
    highs = [
        SwingPivot(index=idx, price=price, kind="high")
        for idx, price in _confirmed_pivot_highs(high_arr, k)
    ]
    return lows, highs


def last_swing_direction(frame: pd.DataFrame, row_index: int) -> float:
    """Signed swing direction from market structure column when present."""
    if row_index < 0 or row_index >= len(frame):
        return 0.0
    row = frame.iloc[row_index]
    if "last_swing_dir" in row.index:
        try:
            return float(row["last_swing_dir"])
        except (TypeError, ValueError):
            return 0.0
    return 0.0