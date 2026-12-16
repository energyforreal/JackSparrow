"""Enrich simulated trades with TCP setup context."""

from __future__ import annotations

from typing import Any, Mapping

from agent.strategy.tcp.contract import TcpParams, TcpSetup
from agent.strategy.tcp.tcp_entry import BreakoutResult
from research.swinging.tcp_execution_sim import SimTrade


def _pattern_fields(setup: TcpSetup) -> tuple[str | None, float | None]:
    primary = setup.primary_pattern
    if not isinstance(primary, dict):
        return None, None
    name = primary.get("name")
    quality = primary.get("quality")
    return (
        str(name) if name else None,
        float(quality) if quality is not None else None,
    )


def build_trade_record(
    *,
    setup: TcpSetup,
    sim: SimTrade,
    params: TcpParams,
    entry_time: str,
    atr_5m: float,
    breakout: BreakoutResult | None,
    candle_score: float | None,
) -> dict[str, Any]:
    """Attach signal context for research forensics."""
    chart_name, chart_quality = _pattern_fields(setup)
    candles = list(setup.confirmation_candles or [])
    candle_pattern = candles[-1] if candles else None
    stop_dist_atr = abs(sim.entry - float(setup.stop_loss or sim.entry)) / max(atr_5m, 1e-9)
    return {
        "setup_id": sim.setup_id,
        "entry_time": entry_time,
        "exit_time": None,
        "direction": sim.direction,
        "chart_pattern": chart_name,
        "pattern_quality": chart_quality,
        "candle_pattern": candle_pattern,
        "candle_score": candle_score,
        "consolidation_tier": setup.consolidation_tier,
        "breakout_strength_atr": (
            float(breakout.extension_atr) if breakout and breakout.extension_atr is not None else None
        ),
        "breakout_volume_ratio": (
            float(breakout.volume_ratio) if breakout and breakout.volume_ratio is not None else None
        ),
        "stop_distance_atr": stop_dist_atr,
        "target_r_multiple": float(params.take_profit_r_multiple),
        "entry": sim.entry,
        "exit": sim.exit,
        "exit_reason": sim.exit_reason,
        "r_multiple": sim.r_multiple,
        "impulse_detected": bool(setup.impulse_detected),
        "pullback_detected": bool(setup.pullback_detected),
        "pullback_depth_atr": setup.pullback_depth_atr,
    }