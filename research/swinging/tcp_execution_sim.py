"""Realistic TCP trade simulation for historical replay."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import pandas as pd

from agent.core.config import settings
from agent.strategy.contract import MAX_HOLD_BARS, ROUND_TRIP_COST, SLIPPAGE_BPS, SYMBOL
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
    entry_bar_idx: int
    exit_bar_idx: int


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


def _gap_aware_stop_fill(
    *,
    direction: str,
    open_px: float,
    stop: float,
    planned: float,
) -> float:
    """Conservative stop when bar opens beyond stop."""
    if direction == "LONG" and open_px <= stop:
        return open_px
    if direction == "SHORT" and open_px >= stop:
        return open_px
    return planned


def _resolve_intrabar(
    *,
    direction: str,
    open_px: float,
    low: float,
    high: float,
    stop: float,
    take: float,
    mode: IntrabarMode,
) -> tuple[str, float] | None:
    if direction == "LONG" and open_px <= stop:
        px = _slippage_price(open_px, direction=direction, is_entry=False)
        return "stop_loss_hit", px
    if direction == "SHORT" and open_px >= stop:
        px = _slippage_price(open_px, direction=direction, is_entry=False)
        return "stop_loss_hit", px

    hit_sl = (direction == "LONG" and low <= stop) or (direction == "SHORT" and high >= stop)
    hit_tp = (direction == "LONG" and high >= take) or (direction == "SHORT" and low <= take)
    if hit_sl and hit_tp:
        if mode == "tp_first":
            raw = take
            reason = "take_profit_hit"
        elif mode == "mid":
            raw = (stop + take) / 2.0
            reason = "ambiguous_intrabar"
        else:
            raw = stop
            reason = "stop_loss_hit"
        return reason, _slippage_price(raw, direction=direction, is_entry=False)
    if hit_sl:
        raw = _gap_aware_stop_fill(
            direction=direction,
            open_px=open_px,
            stop=stop,
            planned=stop,
        )
        return "stop_loss_hit", _slippage_price(raw, direction=direction, is_entry=False)
    if hit_tp:
        return "take_profit_hit", _slippage_price(take, direction=direction, is_entry=False)
    return None


def funding_cost_for_holding(
    *,
    bar_times: pd.Series,
    entry_bar_idx: int,
    exit_bar_idx: int,
    funding_events: pd.Series | None,
) -> float:
    """Sum funding rates for events strictly after entry bar through exit bar."""
    if funding_events is None or funding_events.empty:
        return 0.0
    entry_ts = pd.Timestamp(bar_times.iloc[entry_bar_idx]).tz_convert("UTC")
    exit_ts = pd.Timestamp(bar_times.iloc[exit_bar_idx]).tz_convert("UTC")
    mask = (funding_events.index > entry_ts) & (funding_events.index <= exit_ts)
    if not mask.any():
        return 0.0
    return float(funding_events.loc[mask].sum())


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
    funding_events: pd.Series | None = None,
    funding_per_bar: float = 0.0,
) -> SimTrade | None:
    """Open at next bar open with slippage; walk forward until SL/TP/timeout."""
    if registry.seen(setup_id):
        return None
    entry_bar_idx = entry_idx + 1
    if entry_bar_idx >= len(five):
        return None
    open_px = float(five.iloc[entry_bar_idx]["open"])
    entry = _slippage_price(open_px, direction=direction, is_entry=True)
    risk = abs(entry - stop)
    if risk <= 0.0:
        return None
    max_hold = int(MAX_HOLD_BARS.get("5m", 48))
    end_idx = min(entry_bar_idx + max_hold, len(five) - 1)
    mode = str(getattr(settings, "sim_intrabar_assumption", "stop_first") or "stop_first")
    if mode not in ("stop_first", "tp_first", "mid"):
        mode = "stop_first"
    exit_price = float(five["close"].iloc[end_idx])
    exit_reason = "time_limit"
    exit_bar_idx = end_idx
    for j in range(entry_bar_idx, end_idx + 1):
        bar = five.iloc[j]
        hi = float(bar["high"])
        lo = float(bar["low"])
        bar_open = float(bar["open"])
        hit = _resolve_intrabar(
            direction=direction,
            open_px=bar_open,
            low=lo,
            high=hi,
            stop=stop,
            take=take,
            mode=mode,  # type: ignore[arg-type]
        )
        if hit is not None:
            exit_reason, exit_price = hit
            exit_bar_idx = j
            break
    if funding_events is not None:
        funding_cost = funding_cost_for_holding(
            bar_times=five["time"],
            entry_bar_idx=entry_bar_idx,
            exit_bar_idx=exit_bar_idx,
            funding_events=funding_events,
        )
    else:
        hold_bars = max(0, exit_bar_idx - entry_bar_idx)
        funding_cost = funding_per_bar * hold_bars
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
        entry_bar_idx=entry_bar_idx,
        exit_bar_idx=exit_bar_idx,
    )


def load_funding_series(data_root: Any, symbol: str = SYMBOL) -> pd.Series | None:
    """Funding rate series indexed by UTC event time."""
    path = data_root / symbol / "funding" / "funding.parquet"
    if not path.is_file():
        alt = data_root / symbol / "5m" / "funding.parquet"
        path = alt if alt.is_file() else path
    if not path.is_file():
        return None
    frame = pd.read_parquet(path)
    if frame.empty or "time" not in frame.columns:
        return None
    col = "funding_rate" if "funding_rate" in frame.columns else frame.columns[-1]
    series = pd.to_numeric(frame[col], errors="coerce").fillna(0.0)
    series.index = pd.to_datetime(frame["time"], utc=True)
    return series.sort_index()