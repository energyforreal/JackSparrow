"""Calendar window helpers."""

import pandas as pd

from agent.strategy.contract import RESOLUTIONS
from research.swinging.tcp_windows import iter_monthly_walk_forward, slice_frames_by_time


def _frames() -> dict[str, pd.DataFrame]:
    times = pd.date_range("2024-01-01", periods=200, freq="5min", tz="UTC")
    five = pd.DataFrame(
        {
            "time": times,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 1.0,
        }
    )
    return {res: five.copy() for res in RESOLUTIONS}


def test_slice_frames_by_time() -> None:
    frames = _frames()
    trimmed = slice_frames_by_time(
        frames,
        start="2024-01-01T01:00:00+00:00",
        end="2024-01-01T02:00:00+00:00",
    )
    assert len(trimmed["5m"]) == 13


def test_iter_monthly_walk_forward_yields_folds() -> None:
    times = pd.date_range("2023-01-01", periods=80_000, freq="5min", tz="UTC")
    five = pd.DataFrame({"time": times, "close": 1.0})
    folds = list(iter_monthly_walk_forward(five, train_months=2, val_months=1))
    assert len(folds) >= 1
    assert folds[0].train_start < folds[0].train_end < folds[0].val_start