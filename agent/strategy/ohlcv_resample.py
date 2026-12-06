"""Resample 5-minute OHLCV into higher timeframes for data-quality checks."""

from __future__ import annotations

from typing import Iterable

import pandas as pd

from agent.strategy.contract import BAR_MINUTES, RESOLUTIONS

_OHLCV = ("open", "high", "low", "close", "volume")
_SOURCE_MINUTES = 5
_STEP = pd.Timedelta(minutes=_SOURCE_MINUTES)
_BARS_PER_BUCKET = {"15m": 3, "1h": 12, "4h": 48}


def dedupe_timestamps(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep the last row for each timestamp."""
    work = _require_ohlcv(frame)
    work["time"] = pd.to_datetime(work["time"], utc=True)
    work = work.sort_values("time", kind="mergesort")
    return work.drop_duplicates("time", keep="last").reset_index(drop=True)


def resample_ohlcv(frame: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Aggregate contiguous 5-minute bars into completed higher-timeframe bars."""
    if timeframe not in _BARS_PER_BUCKET:
        raise ValueError(f"unknown timeframe: {timeframe}")
    work = dedupe_timestamps(frame)
    bucket_delta = pd.Timedelta(minutes=BAR_MINUTES[timeframe])
    expected_count = _BARS_PER_BUCKET[timeframe]
    bucket = work["time"].dt.floor(bucket_delta)
    grouped = work.groupby(bucket, sort=True)
    rows: list[dict[str, object]] = []
    for start, group in grouped:
        if not _bucket_is_complete(group["time"].tolist(), start, expected_count):
            continue
        ordered = group.sort_values("time", kind="mergesort")
        rows.append(
            {
                "time": pd.Timestamp(start),
                "open": float(ordered["open"].iloc[0]),
                "high": float(ordered["high"].max()),
                "low": float(ordered["low"].min()),
                "close": float(ordered["close"].iloc[-1]),
                "volume": float(ordered["volume"].sum()),
            }
        )
    if not rows:
        return pd.DataFrame(columns=["time", *_OHLCV])
    out = pd.DataFrame(rows)
    out["time"] = pd.to_datetime(out["time"], utc=True)
    return out.reset_index(drop=True)


def _require_ohlcv(frame: pd.DataFrame) -> pd.DataFrame:
    work = frame.copy()
    if "time" not in work.columns:
        if "timestamp" not in work.columns:
            raise ValueError("candle frame needs a time or timestamp column")
        work["time"] = work["timestamp"]
    missing = {"time", *_OHLCV} - set(work.columns)
    if missing:
        raise ValueError(f"candle frame is missing columns: {sorted(missing)}")
    return work.loc[:, ["time", *_OHLCV]].copy()


def _bucket_is_complete(
    stamps: Iterable[pd.Timestamp],
    start: pd.Timestamp,
    expected_count: int,
) -> bool:
    origin = pd.Timestamp(start)
    expected = {origin + index * _STEP for index in range(expected_count)}
    seen = [pd.Timestamp(stamp) for stamp in stamps]
    if len(seen) != expected_count or len(set(seen)) != expected_count:
        return False
    return set(seen) == expected