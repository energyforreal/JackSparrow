"""Versioned hypotheses for the trend-consolidation breakout and retest study.

These values are starting points for research. They are not proven market
constants, and nothing in this module enables an order.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any, Mapping

_ACTIVE_PROFILE_PATH = Path("data/swinging/active_profile.json")

TCBR_SPEC_VERSION = "tc-br-v1.0"
TCBR_DECISION_PATH = "trend_consolidation"

ENTRY_POLICIES = (
    "full",
    "breakout_only",
    "breakout_retest",
    "breakout_retest_volatility",
)
MANAGEMENT_MODES = ("fixed", "breakeven", "partial", "trail")

_FIELD_NAMES = None


@dataclass(frozen=True)
class TrendConsolidationParams:
    """Configurable thresholds for one TC-BR experiment.

    Attributes:
        entry_policy: ``full`` applies every gate. The other policies are
            baselines and deliberately drop gates.
        max_stop_atr: Reject a stop wider than this multiple of 15m ATR.
        max_chase_atr: Reject an entry whose reference price is farther than
            this multiple of 15m ATR beyond the broken boundary.
        min_range_atr: Reject a range so narrow that it is not usable.
    """

    primary_trend_timeframe: str = "4h"
    structure_timeframe: str = "1h"
    consolidation_timeframe: str = "15m"
    entry_timeframe: str = "5m"
    min_consolidation_bars: int = 4
    max_consolidation_bars: int = 24
    max_range_atr: float = 3.5
    min_range_atr: float = 0.15
    atr_contraction_ratio: float = 0.85
    bollinger_bandwidth_percentile: float = 40.0
    bollinger_period: int = 20
    volume_contraction_ratio: float = 0.90
    impulse_bars: int = 8
    breakout_buffer_atr: float = 0.10
    breakout_volume_ratio: float = 1.20
    breakout_body_ratio_min: float = 0.45
    breakout_close_location_min: float = 0.65
    breakout_wait_bars: int = 24
    volume_lookback: int = 20
    retest_tolerance_atr: float = 0.25
    retest_observation_bars: int = 8
    max_chase_atr: float = 1.0
    confirm_volume_ratio: float = 1.0
    stop_buffer_atr: float = 0.20
    max_stop_atr: float = 2.0
    min_risk_reward: float = 2.0
    min_total_score: float = 75.0
    watch_score: float = 65.0
    high_quality_score: float = 85.0
    live_watch_score: float = 35.0
    adx_min: float = 22.0
    bos_lookback: int = 12
    max_hold_5m_bars: int = 48
    entry_policy: str = "full"
    require_trend: bool = True
    require_range_width: bool = True
    require_atr_contraction: bool = True
    require_bollinger: bool = True
    require_volume_contraction: bool = False
    require_breakout_confirmation: bool = True
    require_retest: bool = True
    require_candle_confirmation: bool = True
    require_structural_stop: bool = True
    require_risk_reward: bool = True
    use_pattern_confirmation: bool = True
    pattern_consolidation_boost: float = 9.0
    pattern_breakout_boost: float = 2.0
    pattern_retest_boost: float = 3.0
    require_pattern_consolidation: bool = False
    move_stop_to_breakeven: bool = False
    partial_exit: bool = False
    trail_stop: bool = False


def _field_names() -> set[str]:
    global _FIELD_NAMES
    if _FIELD_NAMES is None:
        _FIELD_NAMES = {item.name for item in fields(TrendConsolidationParams)}
    return _FIELD_NAMES


def management_mode(params: TrendConsolidationParams) -> str:
    """Return the single active trade-management variation.

    Args:
        params: Resolved parameters.

    Returns:
        ``fixed``, ``breakeven``, ``partial``, or ``trail``.

    Raises:
        ValueError: If more than one variation is enabled.
    """
    enabled = [
        name
        for name, flag in (
            ("breakeven", params.move_stop_to_breakeven),
            ("partial", params.partial_exit),
            ("trail", params.trail_stop),
        )
        if flag
    ]
    if len(enabled) > 1:
        raise ValueError("management variations must be tested one at a time")
    if not enabled:
        return "fixed"
    return enabled[0]


def registry_params() -> TrendConsolidationParams:
    """Return frozen dataclass defaults without env or promoted profile."""
    return TrendConsolidationParams()


def _active_profile_name() -> str | None:
    """Return the promoted viability profile id, if any."""
    name = os.environ.get("TCBR_VIABILITY_PROFILE", "").strip()
    if name:
        return name
    if not _ACTIVE_PROFILE_PATH.is_file():
        return None
    try:
        payload = json.loads(_ACTIVE_PROFILE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    if isinstance(payload, dict):
        profile = payload.get("profile")
        if isinstance(profile, str) and profile.strip():
            return profile.strip()
    return None


def resolve_params(
    overrides: Mapping[str, Any] | None = None,
) -> TrendConsolidationParams:
    """Build a parameter set from the registry and optional overrides.

    When ``TCBR_VIABILITY_PROFILE`` or ``data/swinging/active_profile.json`` is
    set, the live agent uses that promoted backtest profile as the base instead
    of the frozen dataclass defaults.

    Args:
        overrides: Field names and replacement values. Unknown names are
            rejected so a typo cannot silently keep the default.

    Returns:
        Frozen parameters. Management flags stay off unless one is set.

    Raises:
        ValueError: If a name, policy, or management combination is invalid.
    """
    profile_name = _active_profile_name()
    if profile_name:
        from research.swinging.trend_consolidation_viability import profile_params

        params = profile_params(profile_name)
    else:
        params = TrendConsolidationParams()
    if overrides:
        unknown = sorted(set(overrides) - _field_names())
        if unknown:
            raise ValueError(f"unknown parameters: {unknown}")
        params = replace(params, **dict(overrides))
    if params.entry_policy not in ENTRY_POLICIES:
        raise ValueError(f"unknown entry policy: {params.entry_policy}")
    if params.min_consolidation_bars < 1:
        raise ValueError("minimum consolidation bars must be positive")
    if params.max_consolidation_bars < params.min_consolidation_bars:
        raise ValueError("maximum consolidation bars must cover the minimum")
    if params.min_total_score < params.watch_score:
        raise ValueError("qualified score must be at least the watch score")
    if params.high_quality_score < params.min_total_score:
        raise ValueError("high-quality score must be at least the qualified score")
    if params.live_watch_score <= 0.0 or params.live_watch_score > 49.0:
        raise ValueError("live watch score must be inside the 49-point watch scale")
    management_mode(params)
    return params


def params_for_policy(
    policy: str,
    base: TrendConsolidationParams | None = None,
) -> TrendConsolidationParams:
    """Return parameters for one baseline or the full strategy.

    Args:
        policy: One of ``ENTRY_POLICIES``.
        base: Starting thresholds. The registry default is used when omitted.

    Returns:
        Parameters whose gates match that comparison.

    Raises:
        ValueError: If ``policy`` is unknown.
    """
    if policy not in ENTRY_POLICIES:
        raise ValueError(f"unknown entry policy: {policy}")
    params = base if base is not None else TrendConsolidationParams()
    if policy == "full":
        return replace(params, entry_policy="full")
    if policy == "breakout_only":
        return replace(
            params,
            entry_policy=policy,
            require_retest=False,
            require_candle_confirmation=False,
            require_atr_contraction=False,
            require_bollinger=False,
            require_volume_contraction=False,
        )
    if policy == "breakout_retest":
        return replace(
            params,
            entry_policy=policy,
            require_retest=True,
            require_atr_contraction=False,
            require_bollinger=False,
            require_volume_contraction=False,
        )
    return replace(
        params,
        entry_policy=policy,
        require_retest=True,
        require_atr_contraction=True,
        require_bollinger=True,
        require_volume_contraction=False,
    )
