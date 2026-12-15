"""Realistic TCP trade simulation for historical replay."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import pandas as pd

from agent.core.config import settings
from agent.strategy.contract import MAX_HOLD_BARS, ROUND_TRIP_COST, SLIPPAGE_BPS, SYMBOL
from agent.strategy.tcp.contract import TcpState
from agent.strategy.tcp.setup_execution_ledger import ExecutedSetupRegistry

IntrabarMode = Literal["stop_first", "tp_first", "mid"]


@dataclass
class SimTrade:
    setup_id: str
    direction: str
    entry: float
    exit: float
    r_multiple: float
    exit_reason: str


def _slippage_price(price: float, *, direction: str, is_entry: bool) -> float:
    slip = SLIPPAGE_BPS / 10_000.0
    long_entry = direction == "LONG" and is_entry
    long_exit = direction == "LONG" and not is_entry
    if long_entry:
        return price * (1.0 + slip)
    if long_exit:
        return price * (1.0 - slip)
    if is_entry:
        return price * (1.0 - slip)
    return price * (1.0 + slip)


def _resolve_intrabar(
    *,
    direction: str,
    low: float,
    high: float,
    stop: float,
    take: float,
    mode: IntrabarMode,
) -> tuple[str, float] | None:
    hit_sl = (direction == "LONG" and low <= stop) or (direction == "SHORT" and high >= stop)
    hit_tp = (direction == "LONG" and high >= take) or (direction == "SHORT" and low <= take)
    if hit_sl and hit_tp:
        if mode == "tp_first":
            return "take_profit_hit", take
        if mode == "mid":
            return "stop_loss_hit", (stop + take) / 2.0
        return "stop_loss_hit", stop
    if hit_sl:
        return "stop_loss_hit", stop
    if hit_tp:
        return "take_profit_hit", take
    return None


def simulate_trade_from_entry(
    *,
    five: pd.DataFrame,
    entry_idx: int,
    direction: str,
    planned_entry: float,
    stop: float,
    take: float,
    setup_id: str,
    registry: ExecutedSetupRegistry,
    funding_per_bar: float = 0.0,
) -> SimTrade | None:
    """Open at next bar open with slippage; walk forward until SL/TP/timeout."""
    if registry.seen(setup_id):
        return None
    if entry_idx + 1 >= len(five):
        return None
    open_px = float(five.iloc[entry_idx + 1]["open"])
    entry = _slippage_price(open_px, direction=direction, is_entry=True)
    risk = abs(entry - stop)
    if risk <= 0.0:
        return None
    max_hold = int(MAX_HOLD_BARS.get("5m", 48))
    end_idx = min(entry_idx + 1 + max_hold, len(five) - 1)
    mode = str(getattr(settings, "sim_intrabar_assumption", "stop_first") or "stop_first")
    if mode not in ("stop_first", "tp_first", "mid"):
        mode = "stop_first"
    exit_price = float(five["close"].iloc[end_idx])
    exit_reason = "time_limit"
    funding_cost = 0.0
    for j in range(entry_idx + 1, end_idx + 1):
        bar = five.iloc[j]
        hi = float(bar["high"])
        lo = float(bar["low"])
        hit = _resolve_intrabar(
            direction=direction,
            low=lo,
            high=hi,
            stop=stop,
            take=take,
            mode=mode,  # type: ignore[arg-type]
        )
        if hit is not None:
            exit_reason, raw_px = hit
            exit_price = _slippage_price(raw_px, direction=direction, is_entry=False)
            break
        funding_cost += funding_per_bar
    pnl = (exit_price - entry) if direction == "LONG" else (entry - exit_price)
    r_mult = pnl / risk - ROUND_TRIP_COST - funding_cost
    registry.record(setup_id)
    return SimTrade(
        setup_id=setup_id,
        direction=direction,
        entry=entry,
        exit=exit_price,
        r_multiple=r_mult,
        exit_reason=exit_reason,
    )


def load_funding_series(data_root: Any, symbol: str = SYMBOL) -> pd.Series | None:
    """Optional per-bar funding accrual from parquet funding series."""
    path = data_root / symbol / "funding" / "funding.parquet"
    if not path.is_file():
        return None
    frame = pd.read_parquet(path)
    if frame.empty or "time" not in frame.columns:
        return None
    col = "funding_rate" if "funding_rate" in frame.columns else frame.columns[-1]
    series = pd.to_numeric(frame[col], errors="coerce").fillna(0.0)
    series.index = pd.to_datetime(frame["time"], utc=True)
    return series