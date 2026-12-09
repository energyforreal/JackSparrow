"""Historical 5m replay for TCP using the live state engine."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

import pandas as pd

from agent.strategy.contract import RESOLUTIONS, ROUND_TRIP_COST, SYMBOL
from agent.strategy.quality import normalize_ohlcv
from agent.core.config import settings
from agent.strategy.tcp.contract import TcpState, tcp_mtf_ready_state
from agent.strategy.tcp.engine import TcpStateEngine
from research.swinging.tcp_metrics import funnel_counts, summarize_trades

_ENGINE = TcpStateEngine()


def _load_parquet(root: Path, resolution: str) -> pd.DataFrame:
    path = root / SYMBOL / resolution / "ohlcv.parquet"
    if not path.is_file():
        raise FileNotFoundError(path)
    return normalize_ohlcv(pd.read_parquet(path))


async def replay_tcp(
    *,
    data_root: Path,
    max_bars: int | None = None,
) -> dict[str, Any]:
    """Replay closed 5m bars through TcpStateEngine."""
    settings.tcp_persistence_enabled = False
    frames = {res: _load_parquet(data_root, res) for res in RESOLUTIONS}
    five = frames["5m"]
    if max_bars is not None:
        five = five.iloc[-max_bars:]
        end_time = five["time"].iloc[-1]
        for res in RESOLUTIONS:
            frames[res] = frames[res].loc[frames[res]["time"] <= end_time].reset_index(drop=True)
    trades: list[dict[str, Any]] = []
    active_setup = None
    funnel = {
        "trend_opportunities": 0,
        "zone_approaches": 0,
        "consolidations": 0,
        "breakouts": 0,
        "consolidation_entries": 0,
        "candle_confirmations": 0,
        "candle_waits": 0,
        "candle_gate_enabled": bool(getattr(settings, "tcp_require_candle_confirm", True)),
        "entries_approved": 0,
        "trades_executed": 0,
    }
    for idx in range(50, len(five)):
        as_of = pd.Timestamp(five["time"].iloc[idx]) + pd.Timedelta(minutes=5)
        slice_frames = {
            res: frames[res].loc[frames[res]["time"] <= five["time"].iloc[idx]].reset_index(drop=True)
            for res in RESOLUTIONS
        }
        result = await _ENGINE.advance(
            symbol=SYMBOL,
            frames=slice_frames,
            as_of=as_of,
            interval="5m",
            setup_override=active_setup,
        )
        active_setup = result.setup
        for event, _ in result.events:
            if event == "tcp_trend_identified":
                funnel["trend_opportunities"] += 1
            elif event == "tcp_zone_approached":
                funnel["zone_approaches"] += 1
            elif event == "tcp_consolidation_detected":
                funnel["consolidations"] += 1
            elif event == "tcp_breakout_confirmed":
                funnel["breakouts"] += 1
            elif event == "tcp_consolidation_entry_ready":
                funnel["consolidation_entries"] += 1
            elif event == "tcp_candle_confirmed":
                funnel["candle_confirmations"] += 1
            elif event == "tcp_candle_waiting":
                funnel["candle_waits"] += 1
        setup = result.setup
        ready = tcp_mtf_ready_state(str(getattr(settings, "tcp_entry_mode", "breakout")))
        if setup and setup.state == ready:
            funnel["entries_approved"] += 1
            entry = float(setup.entry_price or 0.0)
            stop = float(setup.stop_loss or 0.0)
            risk = abs(entry - stop)
            if risk <= 0.0:
                continue
            direction = setup.direction
            exit_idx = min(idx + 48, len(five) - 1)
            exit_price = float(five["close"].iloc[exit_idx])
            take = float(setup.take_profit or exit_price)
            for j in range(idx + 1, exit_idx + 1):
                bar = five.iloc[j]
                hi = float(bar["high"])
                lo = float(bar["low"])
                if direction == "LONG":
                    if lo <= stop:
                        exit_price = stop
                        break
                    if hi >= take:
                        exit_price = take
                        break
                else:
                    if hi >= stop:
                        exit_price = stop
                        break
                    if lo <= take:
                        exit_price = take
                        break
            pnl = (exit_price - entry) if direction == "LONG" else (entry - exit_price)
            r_mult = pnl / risk - ROUND_TRIP_COST
            trades.append(
                {
                    "setup_id": setup.setup_id,
                    "entry": entry,
                    "exit": exit_price,
                    "r_multiple": r_mult,
                    "direction": direction,
                }
            )
            funnel["trades_executed"] += 1
    return {
        "funnel": funnel_counts(funnel),
        "summary": summarize_trades(trades),
        "trades": trades,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="TCP historical replay")
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path("data/swinging"),
    )
    parser.add_argument("--max-bars", type=int, default=None)
    args = parser.parse_args()
    report = asyncio.run(replay_tcp(data_root=args.data_root, max_bars=args.max_bars))
    print(report["funnel"])
    print(report["summary"])


if __name__ == "__main__":
    main()