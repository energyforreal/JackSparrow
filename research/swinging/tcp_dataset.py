"""Cached local OHLCV + prepared frames for repeated research replays."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from agent.strategy.contract import RESOLUTIONS, SYMBOL
from agent.strategy.mtf_score import prepare_frame
from agent.strategy.quality import normalize_ohlcv
from research.swinging.tcp_data_fingerprint import load_data_fingerprint
from research.swinging.tcp_execution_sim import load_funding_series
from research.swinging.tcp_windows import slice_frames_by_time, window_metadata


def _load_parquet(root: Path, resolution: str) -> pd.DataFrame:
    path = root / SYMBOL / resolution / "ohlcv.parquet"
    if not path.is_file():
        raise FileNotFoundError(
            f"Missing local OHLCV for {SYMBOL} {resolution}: {path}. "
            "Download historical candles separately; backtests do not fetch live data."
        )
    return normalize_ohlcv(pd.read_parquet(path))


@dataclass
class ReplayDataset:
    """Prepared multi-timeframe frames for one clipped UTC window."""

    data_root: Path
    frames: dict[str, pd.DataFrame]
    funding: pd.Series | None
    fingerprint: dict[str, Any]
    window: dict[str, str]

    @classmethod
    def load(
        cls,
        data_root: Path,
        *,
        start: datetime | pd.Timestamp | str | None = None,
        end: datetime | pd.Timestamp | str | None = None,
        max_bars: int | None = None,
    ) -> ReplayDataset:
        """Load and prepare frames from local parquet only."""
        raw_frames = {res: _load_parquet(data_root, res) for res in RESOLUTIONS}
        if start is not None or end is not None:
            raw_frames = slice_frames_by_time(raw_frames, start=start, end=end)
        five = raw_frames["5m"]
        if max_bars is not None:
            end_time = five.iloc[-max_bars:]["time"].iloc[-1]
            start_time = five.iloc[-max_bars:]["time"].iloc[0]
            raw_frames = {
                res: raw_frames[res]
                .loc[
                    (raw_frames[res]["time"] >= start_time)
                    & (raw_frames[res]["time"] <= end_time)
                ]
                .reset_index(drop=True)
                for res in RESOLUTIONS
            }
        frames = {res: prepare_frame(raw_frames[res]) for res in RESOLUTIONS}
        return cls(
            data_root=data_root,
            frames=frames,
            funding=load_funding_series(data_root),
            fingerprint=load_data_fingerprint(data_root),
            window=window_metadata(frames),
        )