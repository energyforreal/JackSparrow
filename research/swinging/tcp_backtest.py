"""Historical 5m replay for TCP using the live state engine."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

import pandas as pd

from agent.strategy.contract import RESOLUTIONS, SYMBOL
from agent.strategy.quality import normalize_ohlcv
from agent.core.config import settings
from agent.strategy.tcp.contract import TcpState, tcp_mtf_ready_state
from agent.strategy.tcp.engine import TcpStateEngine
from agent.strategy.tcp.setup_execution_ledger import ExecutedSetupRegistry
from research.swinging.tcp_execution_sim import (
    load_funding_series,
    simulate_trade_from_entry,
)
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
    funding = load_funding_series(data_root)
    trades: list[dict[str, Any]] = []
    registry = ExecutedSetupRegistry()
    active_setup = None
    retest = bool(getattr(settings, "tcp_retest_entry_enabled", False))
    ready_state = tcp_mtf_ready_state("breakout", retest_enabled=retest)
    funnel = {
        "trend_opportunities": 0,
        "pullbacks": 0,
        "zone_approaches": 0,
        "zone_selection_rejects": 0,
        "consolidations": 0,
        "consolidation_short_tier": 0,
        "pattern_confirmed": 0,
        "breakouts": 0,
        "rejected_breakouts": 0,
        "candle_confirmations": 0,
        "candle_waits": 0,
        "candle_gate_enabled": bool(getattr(settings, "tcp_require_candle_confirm", True)),
        "entries_approved": 0,
        "trades_executed": 0,
        "duplicate_setup_skips": 0,
        "missed_continuations": 0,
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
                if fields.get("tier") == "SHORT":
                    funnel["consolidation_short_tier"] += 1
            elif event == "tcp_pattern_detected":
                funnel["pattern_confirmed"] += 1
            elif event == "tcp_breakout_confirmed":
                funnel["breakouts"] += 1
            elif event == "tcp_breakout_failed":
                funnel["rejected_breakouts"] += 1
            elif event == "tcp_candle_confirmed":
                funnel["candle_confirmations"] += 1
            elif event == "tcp_candle_waiting":
                funnel["candle_waits"] += 1
        setup = result.setup
        if setup and setup.state == ready_state:
            setup = _ENGINE.mark_entry_approved(setup)
            active_setup = setup
        if setup and setup.state == TcpState.ENTRY_APPROVED.value:
            funnel["entries_approved"] += 1
            if registry.seen(setup.setup_id):
                funnel["duplicate_setup_skips"] += 1
                continue
            stop = float(setup.stop_loss or 0.0)
            take = float(setup.take_profit or 0.0)
            entry_plan = float(setup.entry_price or 0.0)
            if stop <= 0.0 or take <= 0.0 or entry_plan <= 0.0:
                continue
            funding_cost = 0.0
            if funding is not None:
                ts = pd.Timestamp(five["time"].iloc[idx], tz="UTC")
                try:
                    funding_cost = float(funding.asof(ts, method="pad"))
                except (TypeError, ValueError):
                    funding_cost = 0.0
            sim = simulate_trade_from_entry(
                five=five,
                entry_idx=idx,
                direction=setup.direction,
                planned_entry=entry_plan,
                stop=stop,
                take=take,
                setup_id=setup.setup_id,
                registry=registry,
                funding_per_bar=funding_cost,
            )
            if sim is None:
                continue
            trades.append(
                {
                    "setup_id": sim.setup_id,
                    "entry": sim.entry,
                    "exit": sim.exit,
                    "r_multiple": sim.r_multiple,
                    "direction": sim.direction,
                    "exit_reason": sim.exit_reason,
                }
            )
            funnel["trades_executed"] += 1
    disclaimer = (
        "Sim uses next-bar open fills, optional funding, and configured intrabar SL/TP "
        "assumption — not proof of live edge."
    )
    return {
        "funnel": funnel_counts(funnel),
        "summary": summarize_trades(trades),
        "trades": trades,
        "sim_disclaimer": disclaimer,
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
    print(report["sim_disclaimer"])
    print(report["funnel"])
    print(report["summary"])


if __name__ == "__main__":
    main()