"""Tests for Colab swinging data bootstrap (no network)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from agent.strategy.contract import RESOLUTIONS, SYMBOL
from research.swinging.colab.bootstrap_swinging_data import (
    build_mtf_frames_from_five,
    write_swinging_parquet_layout,
)
from research.swinging.tcp_dataset import ReplayDataset


def _synthetic_five_bars(count: int = 480) -> pd.DataFrame:
    """Aligned 5m grid (multiple of 48 for complete 4h buckets)."""
    start = pd.Timestamp("2026-01-01T00:00:00", tz="UTC")
    times = pd.date_range(start, periods=count, freq="5min", tz="UTC")
    base = 100.0
    return pd.DataFrame(
        {
            "time": times,
            "open": base,
            "high": base + 1.0,
            "low": base - 1.0,
            "close": base + 0.1,
            "volume": 10.0,
        }
    )


def test_build_mtf_and_parquet_layout(tmp_path: Path) -> None:
    five_raw = _synthetic_five_bars(480)
    frames = build_mtf_frames_from_five(five_raw)
    assert set(frames) >= set(RESOLUTIONS)
    assert len(frames["5m"]) == 480
    assert len(frames["15m"]) > 0
    assert len(frames["1h"]) > 0
    assert len(frames["4h"]) > 0

    counts = write_swinging_parquet_layout(tmp_path, symbol=SYMBOL, frames=frames)
    assert counts["5m"] == 480
    for resolution in RESOLUTIONS:
        path = tmp_path / SYMBOL / resolution / "ohlcv.parquet"
        assert path.is_file(), resolution

    ds = ReplayDataset.load(tmp_path)
    assert len(ds.frames["5m"]) == 480


def test_resample_requires_complete_buckets() -> None:
    odd = _synthetic_five_bars(47)
    frames = build_mtf_frames_from_five(odd)
    assert frames["4h"].empty