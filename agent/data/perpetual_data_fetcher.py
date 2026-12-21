"""
perpetual_data_fetcher.py
Fetches OHLCV, Funding Rate, Open Interest, and Mark Price from Delta Exchange India
with automatic pagination (handles the 2,000-candle-per-request limit).
Supported timeframes: 5m, 15m, 30m, 1h, 2h ONLY.

Sync helpers are intended for offline scripts. Use async_* functions from async code paths.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Optional

import httpx
import pandas as pd
import requests

BASE_URL = "https://api.india.delta.exchange/v2"
DELTA_INDIA_PUBLIC_CANDLES_URL = f"{BASE_URL}/history/candles"
DELTA_MAX_PAGE_SIZE = 500
MAX_CANDLES_PER_REQUEST = DELTA_MAX_PAGE_SIZE
REQUEST_DELAY_SECONDS = 0.25   # Respect rate limits

VALID_RESOLUTIONS = {"1m", "5m", "15m", "30m", "1h", "2h"}


def _sort_candles(candles: list) -> list:
    """Ascending unix ``time`` (Delta payloads may arrive unsorted)."""
    return sorted(candles, key=lambda row: int(row["time"]))


def _dedup_candles(candles: list) -> list:
    by_time = {int(row["time"]): row for row in candles}
    return [by_time[key] for key in sorted(by_time)]


def _validate_resolution(resolution: str) -> None:
    if resolution not in VALID_RESOLUTIONS:
        raise ValueError(
            f"Invalid resolution '{resolution}'. "
            f"Allowed: {sorted(VALID_RESOLUTIONS)}"
        )


def fetch_candles_paginated(
    symbol_query: str,
    resolution: str,
    start_ts: float,
    end_ts: float,
    verbose: bool = True,
    page_size: int = MAX_CANDLES_PER_REQUEST,
) -> list:
    """Sync paginated fetch (scripts/offline only — blocks the event loop if awaited directly)."""
    _validate_resolution(resolution)

    all_candles = []
    current_start = start_ts
    batch_num = 0

    while current_start < end_ts:
        batch_num += 1
        params = {
            "symbol": symbol_query,
            "resolution": resolution,
            "start": int(current_start),
            "end": int(end_ts),
            "page_size": min(int(page_size), DELTA_MAX_PAGE_SIZE),
        }
        try:
            resp = requests.get(
                DELTA_INDIA_PUBLIC_CANDLES_URL, params=params, timeout=15
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"  [ERROR] {symbol_query} batch {batch_num}: {e}")
            break

        if not data.get("success") or not data.get("result"):
            break

        batch = _sort_candles(data["result"])
        all_candles.extend(batch)

        if verbose:
            print(
                f"  [{symbol_query}] Batch {batch_num}: {len(batch)} candles "
                f"(total: {len(all_candles)})"
            )

        if len(batch) < page_size:
            break

        last_time = int(batch[-1]["time"])
        if last_time <= int(current_start):
            break
        current_start = last_time + 1

        time.sleep(REQUEST_DELAY_SECONDS)

    return _dedup_candles(all_candles)


async def fetch_candles_paginated_async(
    symbol_query: str,
    resolution: str,
    start_ts: float,
    end_ts: float,
    verbose: bool = True,
    page_size: int = MAX_CANDLES_PER_REQUEST,
    client: Optional[httpx.AsyncClient] = None,
) -> list:
    """Async paginated fetch safe for the agent event loop."""
    _validate_resolution(resolution)

    all_candles: list = []
    current_start = start_ts
    batch_num = 0
    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=15.0)

    try:
        if client is None:
            raise RuntimeError("httpx client not initialized")
        while current_start < end_ts:
            batch_num += 1
            params = {
                "symbol": symbol_query,
                "resolution": resolution,
                "start": int(current_start),
                "end": int(end_ts),
                "page_size": min(int(page_size), DELTA_MAX_PAGE_SIZE),
            }
            try:
                resp = await client.get(f"{BASE_URL}/history/candles", params=params)
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                if verbose:
                    print(f"  [ERROR] {symbol_query} batch {batch_num}: {e}")
                break

            if not data.get("success") or not data.get("result"):
                break

            batch = data["result"]
            all_candles.extend(batch)

            if verbose:
                print(
                    f"  [{symbol_query}] Batch {batch_num}: {len(batch)} candles "
                    f"(total: {len(all_candles)})"
                )

            if len(batch) < page_size:
                break

            last_time = batch[-1]["time"]
            if last_time <= current_start:
                break
            current_start = last_time + 1

            await asyncio.sleep(REQUEST_DELAY_SECONDS)
    finally:
        if own_client and client is not None:
            await client.aclose()

    return all_candles


def fetch_candles_until_count(
    symbol_query: str,
    resolution: str,
    target_count: int,
    end_ts: Optional[float] = None,
    max_lookback_days: int = 730,
    verbose: bool = True,
) -> list:
    """Fetch at least `target_count` candles, going backward from end_ts."""
    _validate_resolution(resolution)
    if target_count <= 0:
        raise ValueError("target_count must be > 0")

    if end_ts is None:
        end_ts = time.time()

    period_seconds = {
        "5m": 300,
        "15m": 900,
        "30m": 1800,
        "1h": 3600,
        "2h": 7200,
    }[resolution]

    all_candles: list = []
    current_end = int(end_ts)
    lookback_limit_ts = int(current_end - max_lookback_days * 24 * 3600)
    window_candles = MAX_CANDLES_PER_REQUEST

    loop = 0
    while len(all_candles) < target_count and current_end > lookback_limit_ts:
        loop += 1
        batch_start = max(lookback_limit_ts, current_end - window_candles * period_seconds)
        batch = fetch_candles_paginated(
            symbol_query,
            resolution,
            start_ts=batch_start,
            end_ts=current_end,
            verbose=verbose,
            page_size=MAX_CANDLES_PER_REQUEST,
        )

        if not batch:
            if window_candles > 100:
                window_candles = max(100, window_candles // 2)
                if verbose:
                    print(
                        f"  [WARN] empty batch at loop {loop}; "
                        f"shrinking window to {window_candles} bars"
                    )
                continue
            if verbose:
                print(f"  [WARN] No candles returned at loop {loop}. stopping")
            break

        window_candles = MAX_CANDLES_PER_REQUEST
        batch = _sort_candles(batch)
        if all_candles:
            oldest_existing = int(all_candles[0]["time"])
            batch = [row for row in batch if int(row["time"]) < oldest_existing]
            if not batch:
                current_end = oldest_existing - 1
                continue
        all_candles = batch + all_candles

        if verbose:
            print(f"  [INFO] loop {loop}: collected {len(all_candles)} / {target_count} candles")

        first_ts = int(batch[0]["time"])
        if first_ts <= 0 or first_ts <= lookback_limit_ts:
            break

        current_end = first_ts - 1
        time.sleep(REQUEST_DELAY_SECONDS)

    all_candles = _dedup_candles(all_candles)
    if len(all_candles) > target_count:
        all_candles = all_candles[-target_count:]

    if verbose:
        print(f"  [RESULT] Total candles collected: {len(all_candles)}")

    return all_candles


def fetch_delta_india_ohlcv_until(
    symbol: str,
    resolution: str,
    target_count: int,
    *,
    end_ts: Optional[float] = None,
    max_lookback_days: int = 730,
    verbose: bool = True,
) -> list:
    """Public Delta Exchange India OHLCV (``api.india.delta.exchange``)."""
    return fetch_candles_until_count(
        symbol,
        resolution,
        target_count,
        end_ts=end_ts,
        max_lookback_days=max_lookback_days,
        verbose=verbose,
    )


def build_perpetual_feature_matrix(
    symbol: str = "BTCUSD",
    resolution: str = "1h",
    days_back: int = 90,
    end_ts: Optional[float] = None,
    save_path: Optional[Path] = None,
) -> pd.DataFrame:
    if end_ts is None:
        end_ts = time.time()
    start_ts = end_ts - (days_back * 24 * 3600)

    print(f"\n=== Building Perpetual Feature Matrix ===")
    print(f"Symbol: {symbol} | Resolution: {resolution} | Days: {days_back}")

    print("\n[1/4] Fetching OHLCV...")
    raw_ohlcv = fetch_candles_paginated(symbol, resolution, start_ts, end_ts)
    df_ohlcv = pd.DataFrame(raw_ohlcv)

    print("\n[2/4] Fetching Mark Price...")
    raw_mark = fetch_candles_paginated(f"MARK:{symbol}", resolution, start_ts, end_ts)
    df_mark = pd.DataFrame(raw_mark)[["time", "close"]].rename(columns={"close": "mark_price"})

    print("\n[3/4] Fetching Funding Rate...")
    raw_funding = fetch_candles_paginated(f"FUNDING:{symbol}", resolution, start_ts, end_ts)
    df_funding = pd.DataFrame(raw_funding)[["time", "close"]].rename(columns={"close": "funding_rate"})

    print("\n[4/4] Fetching Open Interest...")
    raw_oi = fetch_candles_paginated(f"OI:{symbol}", resolution, start_ts, end_ts)
    df_oi = pd.DataFrame(raw_oi)[["time", "close"]].rename(columns={"close": "open_interest"})

    df = df_ohlcv.merge(df_mark, on="time", how="left")
    df = df.merge(df_funding, on="time", how="left")
    df = df.merge(df_oi, on="time", how="left")

    df["datetime"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("datetime").sort_index()
    df = df.drop(columns=["time"], errors="ignore")

    df[["funding_rate", "open_interest", "mark_price"]] = (
        df[["funding_rate", "open_interest", "mark_price"]].ffill()
    )

    print(f"\n✅ Feature matrix ready: {len(df)} rows × {len(df.columns)} columns")
    print(f"   Date range: {df.index[0]} → {df.index[-1]}")

    if save_path:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(save_path)
        print(f"   Saved to: {save_path}")

    return df


def get_live_orderbook_features(symbol: str = "BTCUSD") -> dict:
    try:
        resp = requests.get(f"{BASE_URL}/tickers/{symbol}", timeout=5)
        resp.raise_for_status()
        data = resp.json()
        quotes = data.get("result", {}).get("quotes", {})
        bid_size = float(quotes.get("bid_size", 0))
        ask_size = float(quotes.get("ask_size", 0))
        total = bid_size + ask_size
        imbalance = (bid_size - ask_size) / total if total > 0 else 0.0
        result = data.get("result") or {}
        turnover_raw = result.get("turnover_usd")
        if turnover_raw is None and str(result.get("turnover_symbol") or "").upper() == "USD":
            turnover_raw = result.get("turnover")
        turnover_usd = 0.0
        if turnover_raw is not None:
            try:
                turnover_usd = float(turnover_raw)
            except (TypeError, ValueError):
                turnover_usd = 0.0
        return {
            "bid_size": bid_size,
            "ask_size": ask_size,
            "ob_imbalance": imbalance,
            "turnover_usd": turnover_usd,
        }
    except Exception:
        return {"bid_size": 0, "ask_size": 0, "ob_imbalance": 0.0, "turnover_usd": 0}
