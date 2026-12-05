"""Alternate TC-BR params and gates for viability backtests.

Each profile is replayed offline. Nothing here places an order. A profile
that wins on the train split may be promoted into ``TrendConsolidationParams``
after review.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, replace
from typing import Any

from research.swinging.trend_consolidation_params import (
    ENTRY_POLICIES,
    TrendConsolidationParams,
    params_for_policy,
    registry_params,
)

ProfileFactory = Callable[[], TrendConsolidationParams]


def _gate_snapshot(params: TrendConsolidationParams) -> dict[str, Any]:
    """Return gate flags and thresholds that most affect fills."""
    data = asdict(params)
    keys = (
        "entry_policy",
        "min_total_score",
        "watch_score",
        "adx_min",
        "min_risk_reward",
        "max_stop_atr",
        "breakout_wait_bars",
        "retest_observation_bars",
        "breakout_body_ratio_min",
        "breakout_volume_ratio",
        "require_trend",
        "require_range_width",
        "require_atr_contraction",
        "require_bollinger",
        "require_breakout_confirmation",
        "require_retest",
        "require_candle_confirmation",
        "require_structural_stop",
        "require_risk_reward",
    )
    return {key: data[key] for key in keys}


def viability_profiles() -> list[tuple[str, ProfileFactory]]:
    """Build the ordered list of profiles to replay.

    Returns:
        Named factories. Each call returns a fresh parameter object.
    """
    rows: list[tuple[str, ProfileFactory]] = [
        ("live_full", registry_params),
    ]
    for policy in ENTRY_POLICIES:
        name = f"policy_{policy}"

        def _policy_factory(policy_name: str = policy) -> TrendConsolidationParams:
            return params_for_policy(policy_name)

        rows.append((name, _policy_factory))

    rows.extend(
        [
            (
                "funnel_breakout_retest_rr15",
                lambda: replace(
                    params_for_policy("breakout_retest"),
                    min_total_score=65.0,
                    watch_score=65.0,
                    min_risk_reward=1.5,
                    require_candle_confirmation=False,
                ),
            ),
            (
                "funnel_breakout_only_rr15",
                lambda: replace(
                    params_for_policy("breakout_only"),
                    min_total_score=65.0,
                    watch_score=65.0,
                    min_risk_reward=1.5,
                    require_candle_confirmation=False,
                ),
            ),
            (
                "funnel_no_retest_rr15",
                lambda: replace(
                    registry_params(),
                    require_retest=False,
                    min_total_score=65.0,
                    watch_score=65.0,
                    min_risk_reward=1.5,
                    require_candle_confirmation=False,
                ),
            ),
            (
                "funnel_extended_wait",
                lambda: replace(
                    registry_params(),
                    breakout_wait_bars=48,
                    retest_observation_bars=16,
                    retest_tolerance_atr=0.35,
                ),
            ),
            (
                "funnel_relaxed_breakout",
                lambda: replace(
                    params_for_policy("breakout_retest"),
                    breakout_body_ratio_min=0.35,
                    breakout_volume_ratio=1.05,
                    breakout_close_location_min=0.55,
                    breakout_buffer_atr=0.05,
                    min_total_score=65.0,
                    watch_score=65.0,
                ),
            ),
            (
                "funnel_soft_score_rr",
                lambda: replace(
                    params_for_policy("breakout_retest"),
                    min_total_score=55.0,
                    watch_score=55.0,
                    min_risk_reward=1.2,
                    require_candle_confirmation=False,
                    require_risk_reward=False,
                    max_stop_atr=2.5,
                ),
            ),
            (
                "funnel_breakout_only_aggressive",
                lambda: replace(
                    params_for_policy("breakout_only"),
                    min_total_score=55.0,
                    watch_score=55.0,
                    min_risk_reward=1.2,
                    require_candle_confirmation=False,
                    require_risk_reward=False,
                    require_structural_stop=False,
                    breakout_body_ratio_min=0.35,
                    breakout_volume_ratio=1.05,
                ),
            ),
            (
                "funnel_waive_confirm_rr",
                lambda: replace(
                    registry_params(),
                    require_retest=False,
                    require_candle_confirmation=False,
                    require_risk_reward=False,
                    min_total_score=60.0,
                    watch_score=60.0,
                    min_risk_reward=1.2,
                ),
            ),
            (
                "funnel_low_adx",
                lambda: replace(
                    params_for_policy("breakout_retest"),
                    adx_min=18.0,
                    min_total_score=65.0,
                    watch_score=65.0,
                ),
            ),
            (
                "funnel_no_bollinger_atr",
                lambda: replace(
                    params_for_policy("breakout_retest"),
                    require_bollinger=False,
                    require_atr_contraction=False,
                    require_volume_contraction=False,
                    min_total_score=65.0,
                    watch_score=65.0,
                ),
            ),
            (
                "stage_b_adx_18",
                lambda: replace(registry_params(), adx_min=18.0),
            ),
            (
                "stage_b_adx_20",
                lambda: replace(registry_params(), adx_min=20.0),
            ),
            (
                "stage_c_relaxed_breakout",
                lambda: replace(
                    registry_params(),
                    breakout_body_ratio_min=0.35,
                    breakout_volume_ratio=1.05,
                    breakout_close_location_min=0.55,
                    breakout_buffer_atr=0.05,
                ),
            ),
            (
                "stage_d_policy_breakout_only",
                lambda: params_for_policy("breakout_only", registry_params()),
            ),
            (
                "stage_e_low_adx_relaxed_breakout",
                lambda: replace(
                    params_for_policy("breakout_retest", registry_params()),
                    adx_min=18.0,
                    breakout_body_ratio_min=0.35,
                    breakout_volume_ratio=1.05,
                    breakout_close_location_min=0.55,
                    breakout_buffer_atr=0.05,
                ),
            ),
        ]
    )
    return rows


def profile_params(name: str) -> TrendConsolidationParams:
    """Resolve one profile by name.

    Args:
        name: Profile id from :func:`viability_profiles`.

    Returns:
        Parameters for that profile.

    Raises:
        ValueError: When the name is unknown.
    """
    for label, factory in viability_profiles():
        if label == name:
            return factory()
    raise ValueError(f"unknown profile: {name}")


def apply_profile_to_defaults(name: str) -> TrendConsolidationParams:
    """Return parameters suitable for replacing registry defaults.

    Args:
        name: Winning profile id.

    Returns:
        Frozen params to merge into ``TrendConsolidationParams`` field defaults.
    """
    return profile_params(name)