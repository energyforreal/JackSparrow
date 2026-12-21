"""Fetch OHLCV in-session and write the local swinging parquet layout for TCP replay."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Mapping

import pandas as pd

from agent.data.historical_data_loader import CCXT_AVAILABLE, _fetch_binance_candles
from agent.data.perpetual_data_fetcher import fetch_candles_paginated, fetch_candles_until_count
from agent.strategy.contract import RESOLUTIONS, SYMBOL
from agent.strategy.ohlcv_resample import resample_ohlcv
from agent.strategy.quality import build_manifest, normalize_ohlcv, write_json

_RESAMPLE_FROM_5M = ("15m", "1h", "4h")


def build_mtf_frames_from_five(five_raw: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Normalize 5m candles and derive higher timeframes via causal resample."""
    five = normalize_ohlcv(five_raw)
    frames: dict[str, pd.DataFrame] = {"5m": five}
    for resolution in _RESAMPLE_FROM_5M:
        frames[resolution] = resample_ohlcv(five, resolution)
    return frames


def write_swinging_parquet_layout(
    data_root: Path,
    *,
    symbol: str,
    frames: Mapping[str, pd.DataFrame],
) -> dict[str, int]:
    """Write parquets and refresh ``ohlcv_manifest.json`` for each resolution."""
    counts: dict[str, int] = {}
    for resolution in RESOLUTIONS:
        frame = frames.get(resolution)
        if frame is None or frame.empty:
            raise ValueError(f"missing or empty frame for {resolution}")
        dest = data_root / symbol / resolution / "ohlcv.parquet"
        dest.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(dest, index=False)
        manifest = build_manifest(
            frame,
            symbol=symbol,
            resolution=resolution,
            kind="ohlcv",
        )
        write_json(dest.parent / "ohlcv_manifest.json", manifest)
        counts[resolution] = len(frame)
    return counts


def write_funding_parquet(
    data_root: Path,
    *,
    symbol: str,
    funding_frame: pd.DataFrame,
) -> None:
    """Persist funding rates for ``load_funding_series``."""
    dest = data_root / symbol / "funding" / "funding.parquet"
    dest.parent.mkdir(parents=True, exist_ok=True)
    funding_frame.to_parquet(dest, index=False)


def fetch_funding_frame(
    symbol: str,
    *,
    start_ts: float,
    end_ts: float,
) -> pd.DataFrame | None:
    """Fetch funding history from Delta (``FUNDING:SYMBOL``)."""
    try:
        raw = fetch_candles_paginated(
            f"FUNDING:{symbol}",
            "1h",
            start_ts,
            end_ts,
            verbose=False,
        )
    except (OSError, ValueError) as exc:
        print(f"[WARN] funding fetch failed: {exc}")
        return None
    if not raw:
        return None
    df = pd.DataFrame(raw)
    if df.empty or "time" not in df.columns:
        return None
    out = pd.DataFrame(
        {
            "time": pd.to_datetime(df["time"], unit="s", utc=True),
            "funding_rate": pd.to_numeric(df["close"], errors="coerce").fillna(0.0),
        }
    )
    return out.sort_values("time").reset_index(drop=True)


def _fetch_five_raw(
    symbol: str,
    target_count: int,
    *,
    aggressive: bool,
) -> pd.DataFrame:
    """Delta backward pagination; optional Binance ccxt fallback."""
    print(f"  [delta] fetch_candles_until_count target={target_count}...")
    candles = fetch_candles_until_count(
        symbol,
        "5m",
        target_count,
        verbose=True,
    )
    if len(candles) < target_count and aggressive and CCXT_AVAILABLE:
        print(
            f"[WARN] Delta returned {len(candles)} bars; trying Binance ccxt fallback..."
        )
        candles = _fetch_binance_candles(
            symbol.replace("USD", "/USDT"),
            "5m",
            target_count,
        )
    if len(candles) < target_count:
        print(
            f"[WARN] historical fetch returned {len(candles)} / {target_count} bars"
        )
    if not candles:
        return pd.DataFrame()
    df = pd.DataFrame(candles)
    df["datetime"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df.sort_values("datetime").reset_index(drop=True)


def bootstrap_swinging_data(
    data_root: Path,
    *,
    symbol: str = SYMBOL,
    target_bars_5m: int = 26_000,
    min_bars_5m: int | None = None,
    fetch_funding: bool = True,
    aggressive: bool = True,
) -> dict[str, int]:
    """Download 5m history, build MTF parquets under ``data_root``."""
    print(f"Fetching {symbol} 5m candles (target={target_bars_5m})...")
    five_raw = _fetch_five_raw(
        symbol,
        target_bars_5m,
        aggressive=aggressive,
    )
    if five_raw is None or five_raw.empty:
        raise RuntimeError("no 5m candles returned from historical fetch")
    got = len(five_raw)
    floor = min_bars_5m if min_bars_5m is not None else max(5_000, int(target_bars_5m * 0.85))
    if got < floor:
        raise RuntimeError(
            f"bootstrap fetched only {got} 5m bars (need>={floor}, target={target_bars_5m}). "
            "Delta pagination may have stopped early; retry with ccxt fallback "
            "(omit --no-ccxt-fallback) or lower TARGET_BARS_5M."
        )
    if got < target_bars_5m:
        print(
            f"[WARN] fetched {got} bars, below target {target_bars_5m} "
            f"(continuing; min floor {floor} satisfied)"
        )
    if "time" not in five_raw.columns and "datetime" in five_raw.columns:
        five_raw = five_raw.rename(columns={"datetime": "time"})
    frames = build_mtf_frames_from_five(five_raw)
    counts = write_swinging_parquet_layout(data_root, symbol=symbol, frames=frames)
    print("Wrote OHLCV:", counts)

    if fetch_funding:
        five = frames["5m"]
        times = pd.to_datetime(five["time"], utc=True)
        start_ts = float(times.iloc[0].timestamp())
        end_ts = float(times.iloc[-1].timestamp()) + 300.0
        funding = fetch_funding_frame(symbol, start_ts=start_ts, end_ts=end_ts)
        if funding is not None and not funding.empty:
            write_funding_parquet(data_root, symbol=symbol, funding_frame=funding)
            print(f"Wrote funding rows={len(funding)}")
        else:
            print("[WARN] skipping funding parquet (fetch empty or failed)")
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bootstrap swinging parquet data for TCP Colab replay"
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path("data/swinging"),
    )
    parser.add_argument("--symbol", type=str, default=SYMBOL)
    parser.add_argument("--target-bars", type=int, default=26_000)
    parser.add_argument(
        "--min-bars",
        type=int,
        default=None,
        help="Minimum 5m bars required (default: max(5000, 85%% of --target-bars))",
    )
    parser.add_argument(
        "--no-funding",
        action="store_true",
        help="Skip funding rate download",
    )
    parser.add_argument(
        "--no-ccxt-fallback",
        action="store_true",
        help="Do not fall back to ccxt when Delta returns short history",
    )
    args = parser.parse_args()
    t0 = time.perf_counter()
    bootstrap_swinging_data(
        args.data_root,
        symbol=args.symbol,
        target_bars_5m=args.target_bars,
        min_bars_5m=args.min_bars,
        fetch_funding=not args.no_funding,
        aggressive=not args.no_ccxt_fallback,
    )
    elapsed = time.perf_counter() - t0
    print(f"Bootstrap done in {elapsed:.1f}s")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"bootstrap failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc