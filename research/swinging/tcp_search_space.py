"""Staged Optuna search spaces for TCP (mandatory pattern + candle gates)."""

from __future__ import annotations

from typing import Any, Callable, Mapping

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import tcp_params_merge

_STAGE_NAMES = (
    "breakout",
    "risk",
    "candle",
    "consolidation",
    "trend_zone",
    "joint",  # legacy full grid
)

_MANDATORY = {
    "require_candle_confirm": True,
    "require_primary_pattern": True,
}


def stage_names() -> tuple[str, ...]:
    return _STAGE_NAMES


def _suggest_breakout(trial: Any) -> dict[str, Any]:
    return {
        "breakout_buffer_atr": trial.suggest_float("breakout_buffer_atr", 0.0, 0.3),
        "breakout_min_strength_atr": trial.suggest_float(
            "breakout_min_strength_atr", 0.02, 0.5
        ),
        "breakout_max_extension_atr": trial.suggest_float(
            "breakout_max_extension_atr", 0.75, 2.0
        ),
        "breakout_min_volume_ratio": trial.suggest_float(
            "breakout_min_volume_ratio", 0.0, 1.5
        ),
        "setup_ttl_hours": trial.suggest_float("setup_ttl_hours", 12.0, 72.0),
        **_MANDATORY,
    }


def _suggest_risk(trial: Any) -> dict[str, Any]:
    return {
        "stop_buffer_atr": trial.suggest_float("stop_buffer_atr", 0.1, 0.6),
        "take_profit_r_multiple": trial.suggest_float("take_profit_r_multiple", 1.5, 4.0),
        "max_stop_atr": trial.suggest_float("max_stop_atr", 3.0, 8.0),
        **_MANDATORY,
    }


def _suggest_candle(trial: Any) -> dict[str, Any]:
    return {
        "candle_confirm_min_score": trial.suggest_float(
            "candle_confirm_min_score", 0.45, 0.85
        ),
        "candle_geometry_gate": True,
        **_MANDATORY,
    }


def _suggest_consolidation(trial: Any) -> dict[str, Any]:
    short_bars = trial.suggest_int("consolidation_tier_short_bars", 4, 12)
    extended = trial.suggest_int("consolidation_tier_extended_bars", short_bars + 4, 28)
    return {
        "consolidation_bars": trial.suggest_int("consolidation_bars", 5, 25),
        "consolidation_range_atr_max": trial.suggest_float(
            "consolidation_range_atr_max", 1.0, 4.0
        ),
        "consolidation_tier_short_bars": short_bars,
        "consolidation_tier_extended_bars": extended,
        "pullback_max_depth_atr": trial.suggest_float("pullback_max_depth_atr", 1.0, 5.0),
        "impulse_min_range_atr": trial.suggest_float("impulse_min_range_atr", 0.8, 2.5),
        **_MANDATORY,
    }


def _suggest_trend_zone(trial: Any) -> dict[str, Any]:
    return {
        "adx_floor": trial.suggest_float("adx_floor", 15.0, 35.0),
        "zone_proximity_atr": trial.suggest_float("zone_proximity_atr", 0.25, 1.5),
        "ema_slope_lookback": trial.suggest_int("ema_slope_lookback", 2, 6),
        "pivot_lookback": trial.suggest_int("pivot_lookback", 2, 6),
        **_MANDATORY,
    }


def _suggest_joint(trial: Any) -> dict[str, Any]:
    overrides = {**_suggest_breakout(trial)}
    for fn in (_suggest_risk, _suggest_candle, _suggest_consolidation, _suggest_trend_zone):
        for key, value in fn(trial).items():
            if key not in _MANDATORY:
                overrides[key] = value
    return overrides


_STAGE_FN: dict[str, Callable[[Any], Mapping[str, Any]]] = {
    "breakout": _suggest_breakout,
    "risk": _suggest_risk,
    "candle": _suggest_candle,
    "consolidation": _suggest_consolidation,
    "trend_zone": _suggest_trend_zone,
    "joint": _suggest_joint,
}


def suggest_tcp_params(
    trial: Any,
    base: TcpParams,
    *,
    stage: str = "joint",
    frozen: Mapping[str, Any] | None = None,
) -> TcpParams:
    """Sample parameters for a research stage; prior winners stay in ``frozen``."""
    if stage not in _STAGE_FN:
        raise ValueError(f"unknown stage {stage!r}; choose from {_STAGE_NAMES}")
    seed = tcp_params_merge(base, frozen or {})
    overrides = dict(_STAGE_FN[stage](trial))
    return tcp_params_merge(seed, overrides)


# backward compatible alias
def suggest_tcp_params_joint(trial: Any, base: TcpParams) -> TcpParams:
    return suggest_tcp_params(trial, base, stage="joint")