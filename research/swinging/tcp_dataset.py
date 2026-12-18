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
from research.swinging.tcp_research_constants import TCP_REPLAY_WARMUP_BARS_5M
from research.swinging.tcp_windows import _to_utc, slice_frames_by_time


def _load_parquet(root: Path, resolution: str) -> pd.DataFrame:
    path = root / SYMBOL / resolution / "ohlcv.parquet"
    if not path.is_file():
        raise FileNotFoundError(
            f"Missing local OHLCV for {SYMBOL} {resolution}: {path}. "
            "Download historical candles separately; backtests do not fetch live data."
        )
    return normalize_ohlcv(pd.read_parquet(path))


def _eval_bar_bounds(
    five: pd.DataFrame,
    *,
    eval_start: pd.Timestamp | None,
    eval_end: pd.Timestamp | None,
) -> tuple[int, int]:
    """Inclusive bar indices on ``five`` for the evaluation window."""
    n = len(five)
    if n == 0:
        return 0, -1
    times = pd.to_datetime(five["time"], utc=True)
    start_i = 0
    end_i = n - 1
    if eval_start is not None:
        ge = times >= eval_start
        if not ge.any():
            raise ValueError("eval_start after all bars in load window")
        start_i = int(ge.to_numpy().argmax())
    if eval_end is not None:
        le = times <= eval_end
        if not le.any():
            raise ValueError("eval_end before all bars in load window")
        end_i = int(le.to_numpy().nonzero()[0][-1])
    if start_i > end_i:
        raise ValueError("empty evaluation window")
    return start_i, end_i


@dataclass
class ReplayDataset:
    """Prepared multi-timeframe frames with optional warm-up before eval window."""

    data_root: Path
    frames: dict[str, pd.DataFrame]
    funding: pd.Series | None
    fingerprint: dict[str, Any]
    window: dict[str, str]
    eval_start: pd.Timestamp | None
    eval_end: pd.Timestamp | None
    eval_bar_start: int
    eval_bar_end: int
    warmup_bars: int

    @classmethod
    def load(
        cls,
        data_root: Path,
        *,
        start: datetime | pd.Timestamp | str | None = None,
        end: datetime | pd.Timestamp | str | None = None,
        max_bars: int | None = None,
        warmup_bars: int | None = None,
    ) -> ReplayDataset:
        """Load and prepare frames from local parquet only.

        ``start`` / ``end`` define the **evaluation** window (metrics + funnel).
        When set, raw OHLCV is extended **backward** by ``warmup_bars`` on the
        5m timeline before ``prepare_frame``.
        """
        warm = int(warmup_bars if warmup_bars is not None else TCP_REPLAY_WARMUP_BARS_5M)
        eval_start_ts = _to_utc(start)
        eval_end_ts = _to_utc(end)

        raw_full = {res: _load_parquet(data_root, res) for res in RESOLUTIONS}
        five_full = raw_full["5m"]

        if max_bars is not None and eval_start_ts is None and eval_end_ts is None:
            end_time = five_full.iloc[-max_bars:]["time"].iloc[-1]
            start_time = five_full.iloc[-max_bars:]["time"].iloc[0]
            eval_start_ts = _to_utc(start_time)
            eval_end_ts = _to_utc(end_time)

        raw_frames = raw_full
        if eval_start_ts is not None or eval_end_ts is not None:
            five_times = pd.to_datetime(five_full["time"], utc=True)
            if eval_start_ts is not None:
                eval_pos = int((five_times >= eval_start_ts).argmax())
                load_start_i = max(0, eval_pos - warm)
                load_start_ts = five_times.iloc[load_start_i]
            else:
                load_start_ts = None
            load_end_ts = eval_end_ts
            raw_frames = slice_frames_by_time(
                raw_full,
                start=load_start_ts,
                end=load_end_ts,
            )
        elif max_bars is not None:
            five = raw_frames["5m"]
            end_time = five.iloc[-max_bars:]["time"].iloc[-1]
            start_time = five.iloc[-max_bars:]["time"].iloc[0]
            raw_frames = slice_frames_by_time(
                raw_full,
                start=start_time,
                end=end_time,
            )

        frames = {res: prepare_frame(raw_frames[res]) for res in RESOLUTIONS}
        five = frames["5m"]
        eval_start_i, eval_end_i = _eval_bar_bounds(
            five,
            eval_start=eval_start_ts,
            eval_end=eval_end_ts,
        )
        eval_slice = five.iloc[eval_start_i : eval_end_i + 1]
        eval_window = {
            "start": pd.Timestamp(eval_slice["time"].iloc[0]).isoformat(),
            "end": pd.Timestamp(eval_slice["time"].iloc[-1]).isoformat(),
            "bars_5m": str(len(eval_slice)),
            "warmup_bars_5m": str(warm),
            "load_bars_5m": str(len(five)),
        }
        return cls(
            data_root=data_root,
            frames=frames,
            funding=load_funding_series(data_root),
            fingerprint=load_data_fingerprint(data_root),
            window=eval_window,
            eval_start=eval_start_ts,
            eval_end=eval_end_ts,
            eval_bar_start=eval_start_i,
            eval_bar_end=eval_end_i,
            warmup_bars=warm,
        )