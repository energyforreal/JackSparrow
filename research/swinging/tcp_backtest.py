"""Historical 5m replay for TCP using the live state engine (local data only)."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from dataclasses import asdict
from pathlib import Path
from datetime import datetime
from typing import Any

import pandas as pd

from agent.core.config import settings
from agent.strategy.contract import SYMBOL
from agent.strategy.quality import normalize_ohlcv
from agent.strategy.tcp.contract import (
    TCP_SPEC_VERSION,
    TcpParams,
    TcpState,
    tcp_mtf_ready_state,
)
from agent.strategy.tcp.engine import TcpStateEngine
from agent.strategy.tcp.helpers import row_atr
from agent.strategy.tcp.params import (
    tcp_params_from_settings,
    tcp_params_hash,
    tcp_session_for_replay,
)
from agent.strategy.tcp.setup_execution_ledger import ExecutedSetupRegistry
from research.swinging.tcp_dataset import ReplayDataset
from research.swinging.tcp_execution_sim import simulate_trade_from_entry
from research.swinging.tcp_metrics import funnel_counts, summarize_trades_with_sides
from research.swinging.tcp_rollups import build_trade_rollups
from research.swinging.tcp_frozen_config import tcp_params_for_replay
from research.swinging.tcp_trade_record import build_trade_record


def _bar_time_iso(value: object) -> str:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    else:
        stamp = stamp.tz_convert("UTC")
    return stamp.isoformat()


def _git_sha() -> str | None:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _load_parquet(root: Path, resolution: str) -> pd.DataFrame:
    """Backward-compatible loader for walk-forward scripts."""
    path = root / SYMBOL / resolution / "ohlcv.parquet"
    if not path.is_file():
        raise FileNotFoundError(path)
    return normalize_ohlcv(pd.read_parquet(path))


async def replay_tcp(
    *,
    data_root: Path,
    max_bars: int | None = None,
    start: datetime | pd.Timestamp | str | None = None,
    end: datetime | pd.Timestamp | str | None = None,
    params: TcpParams | None = None,
    engine: TcpStateEngine | None = None,
    dataset: ReplayDataset | None = None,
    label: str | None = None,
    config_source: str = "live_settings",
) -> dict[str, Any]:
    """Replay closed 5m bars through TcpStateEngine."""
    prior_persistence = bool(getattr(settings, "tcp_persistence_enabled", True))
    settings.tcp_persistence_enabled = False
    resolved_params = params or tcp_params_from_settings()
    if params is not None and config_source == "live_settings":
        config_source = "explicit"
    session = tcp_session_for_replay(resolved_params)
    state_engine = engine or TcpStateEngine()
    if dataset is None:
        dataset = ReplayDataset.load(
            data_root, start=start, end=end, max_bars=max_bars
        )
    frames = dataset.frames
    five = frames["5m"]
    funding = dataset.funding
    trades: list[dict[str, Any]] = []
    registry = ExecutedSetupRegistry()
    approved_setups: set[str] = set()
    candle_scores: dict[str, float] = {}
    active_setup = None
    retest = session.retest_entry_enabled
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
        "candle_gate_enabled": bool(resolved_params.require_candle_confirm),
        "entries_approved": 0,
        "trades_executed": 0,
        "duplicate_setup_skips": 0,
        "entries_blocked_open_position": 0,
        "missed_continuations": 0,
    }
    busy_until_bar = -1
    eval_lo = int(getattr(dataset, "eval_bar_start", 0) or 0)
    eval_hi = int(getattr(dataset, "eval_bar_end", len(five) - 1) or len(five) - 1)
    loop_end = min(len(five) - 1, eval_hi)
    try:
        for idx in range(50, loop_end + 1):
            in_eval = eval_lo <= idx <= eval_hi
            as_of = pd.Timestamp(five["time"].iloc[idx]) + pd.Timedelta(minutes=5)
            result = await state_engine.advance(
                symbol=SYMBOL,
                frames=frames,
                as_of=as_of,
                interval="5m",
                setup_override=active_setup,
                session=session,
                prepared_frames=True,
            )
            active_setup = result.setup
            for event, fields in result.events:
                if not in_eval:
                    continue
                if event == "tcp_trend_identified":
                    funnel["trend_opportunities"] += 1
                elif event == "tcp_pullback_detected":
                    funnel["pullbacks"] += 1
                elif event == "tcp_zone_approached":
                    funnel["zone_approaches"] += 1
                elif event == "tcp_zone_selection_rejected":
                    funnel["zone_selection_rejects"] += 1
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
                    sid = str(fields.get("setup_id") or "")
                    if sid and fields.get("score") is not None:
                        candle_scores[sid] = float(fields["score"])
                elif event == "tcp_candle_waiting":
                    funnel["candle_waits"] += 1
            setup = result.setup
            if setup and setup.state == ready_state:
                setup = state_engine.mark_entry_approved(setup)
                active_setup = setup
            if setup and setup.state == TcpState.ENTRY_APPROVED.value:
                if not in_eval or idx + 1 > eval_hi:
                    continue
                if setup.setup_id not in approved_setups:
                    funnel["entries_approved"] += 1
                    approved_setups.add(setup.setup_id)
                if registry.seen(setup.setup_id):
                    funnel["duplicate_setup_skips"] += 1
                    continue
                if idx < busy_until_bar:
                    funnel["entries_blocked_open_position"] += 1
                    continue
                stop = float(setup.stop_loss or 0.0)
                take = float(setup.take_profit or 0.0)
                entry_plan = float(setup.entry_price or 0.0)
                if stop <= 0.0 or take <= 0.0 or entry_plan <= 0.0:
                    continue
                sim = simulate_trade_from_entry(
                    five=five,
                    entry_idx=idx,
                    direction=setup.direction,
                    planned_entry=entry_plan,
                    stop=stop,
                    take=take,
                    setup_id=setup.setup_id,
                    registry=registry,
                    funding_events=funding,
                )
                if sim is None:
                    continue
                busy_until_bar = sim.exit_bar_idx + 1
                row_5m = five.iloc[idx]
                atr_5m = row_atr(row_5m)
                trades.append(
                    build_trade_record(
                        setup=setup,
                        sim=sim,
                        params=resolved_params,
                        entry_time=_bar_time_iso(five["time"].iloc[sim.entry_bar_idx]),
                        atr_5m=atr_5m,
                        breakout=result.breakout,
                        candle_score=candle_scores.get(setup.setup_id),
                    )
                )
                funnel["trades_executed"] += 1
    finally:
        settings.tcp_persistence_enabled = prior_persistence
    disclaimer = (
        "Sim uses next-bar open fills, optional funding, and configured intrabar SL/TP "
        "assumption — not proof of live edge."
    )
    return {
        "label": label,
        "strategy_version": TCP_SPEC_VERSION,
        "git_sha": _git_sha(),
        "config_source": config_source,
        "parameter_hash": tcp_params_hash(resolved_params),
        "params": asdict(resolved_params),
        "data_fingerprint": dataset.fingerprint,
        "window": dataset.window,
        "eval_attribution": {
            "funnel_and_trades": "eval_window_only",
            "warmup_bars_5m": str(getattr(dataset, "warmup_bars", 0)),
        },
        "funnel": funnel_counts(funnel),
        "summary": summarize_trades_with_sides(trades),
        "trade_rollups": build_trade_rollups(trades),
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
    parser.add_argument("--start", type=str, default=None)
    parser.add_argument("--end", type=str, default=None)
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Write full JSON report (default: stdout summary only)",
    )
    parser.add_argument(
        "--frozen-config",
        type=Path,
        default=None,
        help="Optional frozen_config.json; merges params over tcp_params_from_settings()",
    )
    args = parser.parse_args()
    params = tcp_params_for_replay(args.frozen_config)
    report = asyncio.run(
        replay_tcp(
            data_root=args.data_root,
            max_bars=args.max_bars,
            start=args.start,
            end=args.end,
            params=params,
        )
    )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"wrote {args.out}")
    print(report["sim_disclaimer"])
    print(report["window"])
    print(report["funnel"])
    print(report["summary"])


if __name__ == "__main__":
    main()