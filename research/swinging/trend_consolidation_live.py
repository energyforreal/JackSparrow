"""Live evaluation for the trend-consolidation breakout and retest path.

Replays closed bars up to ``as_of`` and returns the decision that belongs on
the last processed 5m close. When the state machine has not qualified an entry
on that bar, a watch-style HOLD is emitted with setup state for the dashboard.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

import pandas as pd

from research.swinging.contract import SYMBOL
from research.swinging.decision_contract import _stamp, build_trend_consolidation_decision
from research.swinging.trend_consolidation_backtest import (
    ReplayResult,
    _Active,
    _closed_row,
    _prepare,
    run_replay,
)
from research.swinging.trend_consolidation_patterns import pattern_labels_for_live
from research.swinging.trend_consolidation_params import (
    TrendConsolidationParams,
    resolve_params,
)
from research.swinging.trend_consolidation_state import (
    BREAKOUT_CONFIRMED,
    BREAKOUT_PENDING,
    CONSOLIDATION_CONFIRMED,
    CONSOLIDATION_FORMING,
    RETEST_CONFIRMED,
    RETEST_PENDING,
    TREND_CONFIRMED,
)
from research.swinging.consolidation_detector import VALID_BEARISH, VALID_BULLISH
from research.swinging.trend_consolidation_chart import attach_chart_levels, chart_levels_for_replay
from research.swinging.trend_consolidation_score import (
    RANGE_MAX,
    STRUCTURE_MAX,
    TREND_MAX,
    WATCH_MAXIMUM,
)
from research.swinging.trend_detector import TrendReading, explain_trend, invalidation_boundary

_VALID = frozenset({VALID_BULLISH, VALID_BEARISH})


@dataclass(frozen=True)
class LiveEvaluation:
    """Outcome of one live TC-BR scoring pass."""

    trading_decision: dict[str, Any]
    watch_state: str
    data_issues: tuple[str, ...]
    tcbr_diag: dict[str, Any]


def _watch_bucket(partial: float) -> str:
    """Bucket a watch score on the watch scale, not the entry scale."""
    if partial >= resolve_params().live_watch_score:
        return "WATCH"
    return "REJECT"


def _reason_for_state(state: str) -> str:
    if state == TREND_CONFIRMED:
        return "tcbr_watch_trend_confirmed"
    if state in (CONSOLIDATION_FORMING, CONSOLIDATION_CONFIRMED):
        return "tcbr_watch_consolidation"
    if state in (BREAKOUT_PENDING, BREAKOUT_CONFIRMED):
        return "tcbr_watch_breakout"
    if state in (RETEST_PENDING, RETEST_CONFIRMED):
        return "tcbr_watch_retest"
    return "tcbr_watch_pipeline"


def _decision_on_bar(result: ReplayResult, bar_stamp: str | None) -> dict[str, Any] | None:
    if not bar_stamp:
        return None
    for item in reversed(result.decisions):
        if item.get("candle_timestamp") == bar_stamp:
            return item
    return None


def _consolidation_watch(consolidation: Any) -> tuple[str, float]:
    """Name a stored range and its watch points.

    A confirmed range keeps the range component. A weak range contributes
    a fraction of its quality so the watch score shows that a candidate
    exists without treating it as qualified. Pattern points stay inside
    that quality figure.

    Args:
        consolidation: Frozen or forming window, or None.

    Returns:
        Status code and points in ``[0, RANGE_MAX]``.
    """
    if consolidation is None:
        return "consolidation_absent", 0.0
    classification = str(getattr(consolidation, "classification", "") or "")
    if classification in _VALID:
        return "consolidation_confirmed", RANGE_MAX
    quality = float(getattr(consolidation, "quality_score", 0.0) or 0.0)
    points = round(min(RANGE_MAX, max(0.0, quality) / 100.0 * RANGE_MAX), 1)
    if classification == "WEAK_CONSOLIDATION":
        return "consolidation_weak", points
    return "consolidation_detected", points


def _structure_points(trend: TrendReading) -> float:
    if trend.aligned and not trend.invalidated:
        return STRUCTURE_MAX
    if abs(float(trend.structural_bias or 0.0)) > 0.0:
        return STRUCTURE_MAX / 2.0
    return 0.0


def _watch_scored(
    *,
    active: _Active | None,
    trend: TrendReading | None,
    decision_time: str | None,
    symbol: str,
) -> dict[str, Any]:
    if active is None:
        invalidation = ["no_active_setup"]
        if trend is not None and trend.state in ("NOT_TRENDING", "TREND_INVALIDATED"):
            invalidation = [trend.state.lower()]
        components: dict[str, float] = {}
        if trend is not None:
            components["trend_4h"] = float(trend.strength or 0.0) * TREND_MAX
            structure = _structure_points(trend)
            if structure > 0.0:
                components["structure_1h"] = structure
        partial = round(sum(components.values()), 1)
        return {
            "signal": "HOLD",
            "tradable": False,
            "total_score": partial,
            "setup_score": partial,
            "entry_score": 0.0,
            "score_bucket": _watch_bucket(partial),
            "score_maximum": WATCH_MAXIMUM,
            "score_stage": "watch",
            "components": components,
            "decision_time": decision_time,
            "setup_id": None,
            "state": "NO_SETUP",
            "consolidation_status": "consolidation_absent",
            "structural_invalidation": None,
            "invalidation": invalidation,
        }
    consolidation = active.consolidation
    components: dict[str, float] = {}
    status, range_points = _consolidation_watch(consolidation)
    if trend is not None:
        components["trend_4h"] = float(trend.strength or 0.0) * TREND_MAX
        structure = _structure_points(trend)
        if structure > 0.0:
            components["structure_1h"] = structure
    if range_points > 0.0:
        components["consolidation_15m"] = range_points
    partial = min(
        WATCH_MAXIMUM,
        sum(components.get(key, 0.0) for key in ("trend_4h", "structure_1h", "consolidation_15m")),
    )
    invalidation = [f"setup_{active.machine.state.lower()}"]
    return {
        "signal": "HOLD",
        "tradable": False,
        "total_score": partial,
        "setup_score": partial,
        "entry_score": 0.0,
        "score_bucket": _watch_bucket(partial),
        "score_maximum": WATCH_MAXIMUM,
        "score_stage": "watch",
        "components": components,
        "decision_time": decision_time,
        "setup_id": active.machine.setup_id,
        "state": active.machine.state,
        "consolidation_high": None if consolidation is None else consolidation.high,
        "consolidation_low": None if consolidation is None else consolidation.low,
        "consolidation_status": status,
        "structural_invalidation": None if trend is None else invalidation_boundary(trend),
        "invalidation": invalidation,
    }


def _trend_diag(
    frames: Mapping[str, pd.DataFrame],
    result: ReplayResult,
    params: TrendConsolidationParams,
    issues: tuple[str, ...],
    invalidation: object,
    held: TrendReading | None = None,
) -> dict[str, Any]:
    """Explain the closed 4h and 1h bars on the last processed 5m close."""
    prepared = _prepare(frames)
    when = result.last_decision_time
    if when is None:
        h4: Mapping[str, Any] = {}
        h1: Mapping[str, Any] = {}
    else:
        h4 = _closed_row(prepared["4h"], "4h", when)
        h1 = _closed_row(prepared["1h"], "1h", when)
    diag = explain_trend(h4, h1, params)
    diag["data_issues"] = list(issues)
    if isinstance(invalidation, (list, tuple)) and invalidation:
        diag["invalidation"] = [str(item) for item in invalidation if str(item).strip()]
    if held is not None and held.persistence:
        diag["persistence"] = held.persistence
        diag["setup_trend_state"] = held.state
    else:
        diag["persistence"] = "not_established"
        diag["setup_trend_state"] = diag.get("trend_state")
    return diag


def _attach_pattern_markers(
    decision: dict[str, Any],
    frames: Mapping[str, pd.DataFrame],
    result: ReplayResult,
) -> dict[str, Any]:
    prepared = _prepare(frames)
    patterns = pattern_labels_for_live(prepared, result.last_decision_time)
    if patterns:
        decision["active_patterns"] = patterns
    return decision


def evaluate_trend_consolidation(
    frames: Mapping[str, pd.DataFrame],
    *,
    as_of: datetime | pd.Timestamp | None = None,
    symbol: str = SYMBOL,
    params: TrendConsolidationParams | None = None,
) -> LiveEvaluation:
    """Score the TC-BR state machine at the last closed 5m bar before ``as_of``.

    Args:
        frames: OHLCV for ``5m``, ``15m``, ``1h``, and ``4h``.
        as_of: Decision clock. Defaults to UTC now.
        symbol: Instrument label on the payload.
        params: Optional parameter override.

    Returns:
        Structured trading decision and any data issues from the replay.
    """
    clock = as_of if as_of is not None else datetime.now(timezone.utc)
    if isinstance(clock, datetime):
        clock = pd.Timestamp(clock)
    resolved = params if params is not None else resolve_params()
    result = run_replay(frames, params=resolved, as_of=clock, symbol=symbol)
    issues = tuple(result.data_issues)
    bar_stamp = _stamp(result.last_decision_time)
    existing = _decision_on_bar(result, bar_stamp)
    direction = None
    if result.end_active is not None:
        direction = result.end_active.machine.direction
    if existing is not None:
        watch = str(existing.get("state") or "QUALIFIED")
        decision = attach_chart_levels(
            dict(existing),
            frames,
            result,
            result.end_trend,
            direction=direction,
        )
        decision = _attach_pattern_markers(decision, frames, result)
        diag = _trend_diag(
            frames,
            result,
            resolved,
            issues,
            decision.get("invalidation"),
            held=result.end_trend,
        )
        decision["tcbr_diag"] = diag
        return LiveEvaluation(
            trading_decision=decision,
            watch_state=watch,
            data_issues=issues,
            tcbr_diag=diag,
        )
    scored = _watch_scored(
        active=result.end_active,
        trend=result.end_trend,
        decision_time=bar_stamp,
        symbol=symbol,
    )
    reason = _reason_for_state(str(scored.get("state") or "NO_SETUP"))
    levels = chart_levels_for_replay(
        frames,
        result,
        result.end_trend,
        consolidation_low=scored.get("consolidation_low"),
        consolidation_high=scored.get("consolidation_high"),
        direction=direction,
    )
    scored["support_zones"] = levels["support_zones"]
    scored["resistance_zones"] = levels["resistance_zones"]
    scored["structural_invalidation"] = levels.get("structural_invalidation")
    decision = build_trend_consolidation_decision(
        symbol=symbol,
        scored=scored,
        reasons=[reason],
    )
    decision = _attach_pattern_markers(decision, frames, result)
    diag = _trend_diag(
        frames,
        result,
        resolved,
        issues,
        decision.get("invalidation"),
        held=result.end_trend,
    )
    decision["tcbr_diag"] = diag
    return LiveEvaluation(
        trading_decision=decision,
        watch_state=str(scored.get("state") or "NO_SETUP"),
        data_issues=issues,
        tcbr_diag=diag,
    )