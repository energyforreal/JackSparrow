"""Constants for causal market-structure features (algorithmic scoring)."""

from __future__ import annotations

from typing import Dict, Tuple

RESOLUTION_MINUTES: Dict[str, int] = {
    "5m": 5,
    "10m": 10,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "2h": 120,
    "4h": 240,
}

HTF_SOURCE_TFS: Tuple[str, ...] = ("15m", "30m", "1h", "2h")
HTF_FEATURE_FIELDS: Tuple[str, ...] = (
    "structure_bias",
    "trend_efficiency",
    "ema21_slope_atr",
    "dist_support_atr",
    "dist_resistance_atr",
    "range_width_atr",
)

NATIVE_STRUCTURE_COLS: Tuple[str, ...] = (
    "hh_count",
    "hl_count",
    "lh_count",
    "ll_count",
    "structure_bias",
    "last_swing_dir",
    "bars_since_swing",
    "swing_amp_atr",
    "unconfirmed_ext_atr",
    "trend_efficiency",
    "displacement_atr",
    "pct_with_trend",
    "price_vs_ema9_atr",
    "price_vs_ema21_atr",
    "price_vs_ema50_atr",
    "price_vs_ema200_atr",
    "ema9_vs_21_atr",
    "ema21_vs_50_atr",
    "ema50_vs_200_atr",
    "ema21_slope_atr",
    "ema50_slope_atr",
    "dist_to_support_atr",
    "dist_to_resistance_atr",
    "support_touch_count",
    "resistance_touch_count",
    "range_width_atr",
    "range_width_pctile",
    "atr_contraction",
    "breakout_size_atr",
    "breakout_vol_ratio",
    "pre_breakout_comp",
    "bars_since_breakout",
    "retest_dist_atr",
    "failed_break",
    "peak_diff_atr",
    "trough_diff_atr",
    "peak_sep_bars",
    "trough_sep_bars",
    "dist_neck_atr",
    "high_slope_atr",
    "low_slope_atr",
    "convergence",
    "width_now_atr",
    "pole_disp_atr",
    "flag_width_atr",
    "flag_slope_atr",
)

HTF_STRUCTURE_COLS: Tuple[str, ...] = tuple(
    f"htf_{tf}_{field}" for tf in HTF_SOURCE_TFS for field in HTF_FEATURE_FIELDS
)

CHART_PATTERN_COL = "chart_pattern_id"