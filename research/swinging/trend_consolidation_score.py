"""Setup quality and entry confirmation scores.

The two scores are added, but a failed mandatory gate rejects the setup even
when the total is high. The score ranks candidates. It is not a probability
and it does not place an order.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from research.swinging.breakout_detector import BreakoutReading
from research.swinging.consolidation_detector import (
    VALID_BEARISH,
    VALID_BULLISH,
    Consolidation,
)
from research.swinging.retest_detector import RetestReading
from research.swinging.trend_consolidation_params import (
    TrendConsolidationParams,
    resolve_params,
)
from research.swinging.trend_consolidation_patterns import (
    breakout_pattern_hits,
    consolidation_pattern_hits,
    retest_pattern_hits,
)
from research.swinging.trend_detector import (
    TREND_DOWN,
    TREND_UP,
    TrendReading,
)

SETUP_POINTS = 70.0
ENTRY_POINTS = 30.0
TREND_MAX = 20.0
STRUCTURE_MAX = 15.0
RANGE_MAX = 14.0
VOLUME_MAX = 4.0
PATTERN_RANGE_MAX = 9.0
PATTERN_BREAKOUT_MAX = 2.0
RETEST_MAX = 12.0
PATTERN_RETEST_MAX = 3.0
CONFIRM_MAX = 5.0
WATCH_MAXIMUM = TREND_MAX + STRUCTURE_MAX + RANGE_MAX
_SETUP_KEYS = (
    "trend_4h",
    "structure_1h",
    "consolidation_15m",
    "volatility_contraction",
    "volume_contraction",
    "pattern_consolidation_15m",
)
_ENTRY_KEYS = ("breakout_strength", "retest_quality", "confirm_5m")
_VALID = frozenset({VALID_BULLISH, VALID_BEARISH})


@dataclass(frozen=True)
class Geometry:
    """Stop, target, and whether the bracket is tradable.

    Attributes:
        accepted: True when the stop and target satisfy the active gates.
        stop: Proposed stop. None when it cannot be placed.
        target: Structural target. None when none sits far enough away.
        risk_reward: Reward divided by risk at the reference entry.
        reason: Empty when accepted, otherwise a rejection code.
    """

    accepted: bool
    stop: float | None
    target: float | None
    risk_reward: float | None
    reason: str


@dataclass(frozen=True)
class ScoreDecision:
    """Rank and gate result for one setup.

    Attributes:
        setup_score: Trend and consolidation points, at most 70.
        entry_score: Breakout and retest points, at most 30.
        total_score: Sum of the two scores, at most 100.
        bucket: ``REJECT``, ``WATCH``, ``QUALIFIED``, or ``HIGH_QUALITY``.
        tradable: True only when every active gate passes and the score
            reaches the qualified threshold.
        failed_gates: Names of mandatory conditions that failed.
        components: Points by component.
    """

    setup_score: float
    entry_score: float
    total_score: float
    bucket: str
    tradable: bool
    failed_gates: tuple[str, ...]
    components: dict[str, float] = field(default_factory=dict)


def _fit_block(
    components: dict[str, float],
    keys: tuple[str, ...],
    raw_total: float,
    cap: float,
) -> float:
    """Cap one block and scale its rows so they add up to the capped total.

    Args:
        components: Mutable point rows. Rows above the cap are reduced
            together. Rows that were not supplied are left absent.
        keys: Rows that belong to this block.
        raw_total: Uncapped block sum supplied by the scorer.
        cap: Block maximum.

    Returns:
        The capped block total.
    """
    raw = max(0.0, float(raw_total))
    capped = min(cap, raw)
    present = [key for key in keys if key in components]
    if raw <= cap or raw <= 0.0 or not present:
        return capped
    factor = capped / raw
    scaled = {key: round(float(components[key]) * factor, 4) for key in present}
    drift = round(capped - sum(scaled.values()), 4)
    last = present[-1]
    scaled[last] = round(scaled[last] + drift, 4)
    components.update(scaled)
    return capped


def _bucket(total: float, params: TrendConsolidationParams) -> str:
    if total < params.watch_score:
        return "REJECT"
    if total < params.min_total_score:
        return "WATCH"
    if total < params.high_quality_score:
        return "QUALIFIED"
    return "HIGH_QUALITY"


def classify_score(
    *,
    setup_score: float,
    entry_score: float,
    gates: Mapping[str, bool],
    components: Mapping[str, float] | None = None,
    params: TrendConsolidationParams | None = None,
) -> ScoreDecision:
    """Apply the score buckets and the non-compensatory gates.

    Args:
        setup_score: Points from the 70-point setup block.
        entry_score: Points from the 30-point entry block.
        gates: Mandatory conditions. A false value rejects the setup.
        components: Optional point breakdown.
        params: Score thresholds.

    Returns:
        Score decision. A high total with a failed gate is not tradable.
    """
    resolved = params if params is not None else resolve_params()
    parts = dict(components or {})
    setup = _fit_block(parts, _SETUP_KEYS, float(setup_score), SETUP_POINTS)
    entry = _fit_block(parts, _ENTRY_KEYS, float(entry_score), ENTRY_POINTS)
    total = setup + entry
    failed = tuple(name for name, passed in gates.items() if not passed)
    bucket = "REJECT" if failed else _bucket(total, resolved)
    tradable = not failed and total >= resolved.min_total_score
    return ScoreDecision(
        setup_score=setup,
        entry_score=entry,
        total_score=total,
        bucket=bucket,
        tradable=tradable,
        failed_gates=failed,
        components=parts,
    )


def score_setup(
    trend: TrendReading,
    consolidation: Consolidation | None,
    breakout: BreakoutReading | None,
    retest: RetestReading | None,
    geometry: Geometry,
    *,
    params: TrendConsolidationParams | None = None,
    pattern_rows: Mapping[str, Mapping[str, Any]] | None = None,
) -> ScoreDecision:
    """Score one completed sequence and apply the hard gates.

    Args:
        trend: 4h and 1h reading.
        consolidation: Frozen 15m range, or None.
        breakout: Breakout reading, or None.
        retest: Retest reading, or None when the policy does not require one.
        geometry: Stop and target check.
        params: Gates and thresholds.

    Returns:
        Score decision. Component points cannot override a failed gate.
    """
    resolved = params if params is not None else resolve_params()
    rows = pattern_rows if isinstance(pattern_rows, Mapping) else {}
    direction = trend.direction if trend.direction in ("long", "short") else "long"
    if consolidation is not None and consolidation.direction in ("long", "short"):
        direction = consolidation.direction
    trend_points = TREND_MAX * trend.strength if trend.state in (TREND_UP, TREND_DOWN) else 0.0
    structure_points = STRUCTURE_MAX if trend.aligned and not trend.invalidated else 0.0
    if consolidation is None:
        range_points = 0.0
        volatility_points = 0.0
        volume_points = 0.0
    else:
        range_points = RANGE_MAX if consolidation.classification in _VALID else 0.0
        volatility_points = 0.0
        if consolidation.atr_contraction_ratio <= resolved.atr_contraction_ratio:
            volatility_points += 3.0
        if consolidation.bb_percentile <= resolved.bollinger_bandwidth_percentile:
            volatility_points += 3.0
        if consolidation.median_range_contracted:
            volatility_points += 2.0
        volume_points = (
            VOLUME_MAX
            if consolidation.volume_ratio <= resolved.volume_contraction_ratio
            else 0.0
        )
    if breakout is None or not breakout.confirmed:
        breakout_points = 0.0
    else:
        breakout_points = 5.0
        if breakout.body_ratio >= resolved.breakout_body_ratio_min:
            breakout_points += 2.0
        if breakout.volume_ratio >= resolved.breakout_volume_ratio:
            breakout_points += 1.0
    if retest is None or not retest.successful:
        retest_points = 0.0
        confirm_points = 0.0
    else:
        retest_points = RETEST_MAX
        confirm_points = CONFIRM_MAX if retest.candle_confirmed else 0.0
    pattern_consolidation_pts = 0.0
    pattern_breakout_pts = 0.0
    pattern_retest_pts = 0.0
    if resolved.use_pattern_confirmation:
        fifteen = rows.get("15m")
        if isinstance(fifteen, Mapping) and consolidation_pattern_hits(fifteen, direction):
            pattern_consolidation_pts = min(
                float(resolved.pattern_consolidation_boost),
                PATTERN_RANGE_MAX,
            )
        if isinstance(fifteen, Mapping) and breakout_pattern_hits(fifteen, direction):
            pattern_breakout_pts = min(float(resolved.pattern_breakout_boost), PATTERN_BREAKOUT_MAX)
        five = rows.get("5m")
        if isinstance(five, Mapping) and retest_pattern_hits(five, direction):
            pattern_retest_pts = min(float(resolved.pattern_retest_boost), PATTERN_RETEST_MAX)
    components = {
        "trend_4h": trend_points,
        "structure_1h": structure_points,
        "consolidation_15m": range_points,
        "volatility_contraction": volatility_points,
        "volume_contraction": volume_points,
        "pattern_consolidation_15m": pattern_consolidation_pts,
        "breakout_strength": breakout_points + pattern_breakout_pts,
        "retest_quality": retest_points + pattern_retest_pts,
        "confirm_5m": confirm_points,
    }
    setup_score = (
        trend_points
        + structure_points
        + range_points
        + volatility_points
        + volume_points
        + pattern_consolidation_pts
    )
    entry_score = (
        breakout_points + retest_points + confirm_points + pattern_breakout_pts + pattern_retest_pts
    )
    gates = {
        "trend": (not resolved.require_trend) or trend.state in (TREND_UP, TREND_DOWN),
        "structure": (not resolved.require_trend) or (trend.aligned and not trend.invalidated),
        "consolidation": consolidation is not None and consolidation.classification in _VALID,
        "breakout": (not resolved.require_breakout_confirmation)
        or (breakout is not None and breakout.confirmed),
        "retest": (not resolved.require_retest) or (retest is not None and retest.successful),
        "confirmation": (not resolved.require_candle_confirmation)
        or (retest is not None and retest.candle_confirmed),
        "stop": (not resolved.require_structural_stop)
        or geometry.accepted
        or geometry.reason != "stop_too_wide",
        "risk_reward": (not resolved.require_risk_reward) or (
            geometry.risk_reward is not None and geometry.risk_reward >= resolved.min_risk_reward
        ),
    }
    if geometry.reason in ("missing_target", "stop_not_beyond_entry", "stop_above_boundary") and (
        resolved.require_structural_stop or resolved.require_risk_reward
    ):
        gates["stop"] = False
    return classify_score(
        setup_score=setup_score,
        entry_score=entry_score,
        gates=gates,
        components=components,
        params=resolved,
    )


def propose_geometry(
    *,
    direction: str,
    entry: float,
    retest_extreme: float,
    atr: float,
    consolidation_high: float,
    consolidation_low: float,
    invalidation: float | None,
    structural_target: float | None,
    params: TrendConsolidationParams | None = None,
) -> Geometry:
    """Place a structural stop and target, or reject the bracket.

    Args:
        direction: ``long`` or ``short``.
        entry: Reference price. Research fills the next open separately.
        retest_extreme: Retest swing low for a long, swing high for a short.
        atr: 15m ATR used for the buffer and the width cap.
        consolidation_high: Frozen range high.
        consolidation_low: Frozen range low.
        invalidation: 1h level the stop must remain beyond.
        structural_target: Next opposing swing. None rejects the trade when
            the risk/reward gate is on.
        params: Buffer, width cap, and minimum R.

    Returns:
        Geometry. A wide stop or a target inside 2R is not accepted.
    """
    resolved = params if params is not None else resolve_params()
    safe_atr = atr if atr > 0.0 else 1e-9
    buffer = resolved.stop_buffer_atr * safe_atr
    if direction == "long":
        stop = retest_extreme - buffer
        if invalidation is not None and invalidation < stop:
            stop = invalidation - buffer
        if stop >= entry or stop >= consolidation_high:
            return Geometry(False, stop, structural_target, None, "stop_not_beyond_entry")
        risk = entry - stop
        if structural_target is None or structural_target <= entry:
            return Geometry(False, stop, structural_target, None, "missing_target")
        reward = structural_target - entry
    else:
        stop = retest_extreme + buffer
        if invalidation is not None and invalidation > stop:
            stop = invalidation + buffer
        if stop <= entry or stop <= consolidation_low:
            return Geometry(False, stop, structural_target, None, "stop_not_beyond_entry")
        risk = stop - entry
        if structural_target is None or structural_target >= entry:
            return Geometry(False, stop, structural_target, None, "missing_target")
        reward = entry - structural_target
    if risk <= 0.0:
        return Geometry(False, stop, structural_target, None, "stop_not_beyond_entry")
    ratio = reward / risk
    if resolved.require_structural_stop and risk > resolved.max_stop_atr * safe_atr:
        return Geometry(False, stop, structural_target, ratio, "stop_too_wide")
    if resolved.require_risk_reward and ratio < resolved.min_risk_reward:
        return Geometry(False, stop, structural_target, ratio, "risk_reward")
    return Geometry(True, stop, structural_target, ratio, "")
