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
from research.swinging.trend_consolidation_backtest import ReplayResult, _Active, run_replay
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
from research.swinging.trend_detector import TrendReading


@dataclass(frozen=True)
class LiveEvaluation:
    """Outcome of one live TC-BR scoring pass."""

    trading_decision: dict[str, Any]
    watch_state: str
    data_issues: tuple[str, ...]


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
        return {
            "signal": "HOLD",
            "tradable": False,
            "total_score": 0.0,
            "setup_score": 0.0,
            "entry_score": 0.0,
            "score_bucket": "REJECT",
            "components": {},
            "decision_time": decision_time,
            "setup_id": None,
            "state": "NO_SETUP",
            "invalidation": invalidation,
        }
    consolidation = active.consolidation
    components: dict[str, float] = {}
    if trend is not None:
        components["trend_4h"] = float(trend.strength or 0.0) * 20.0
        components["structure_1h"] = float(trend.strength or 0.0) * 20.0
    if consolidation is not None:
        components["consolidation_15m"] = float(getattr(consolidation, "quality_score", 0.0) or 0.0)
    partial = min(70.0, sum(components.get(k, 0.0) for k in ("trend_4h", "structure_1h", "consolidation_15m")))
    invalidation = [f"setup_{active.machine.state.lower()}"]
    return {
        "signal": "HOLD",
        "tradable": False,
        "total_score": partial,
        "setup_score": partial,
        "entry_score": 0.0,
        "score_bucket": "WATCH" if partial >= resolve_params().watch_score else "REJECT",
        "components": components,
        "decision_time": decision_time,
        "setup_id": active.machine.setup_id,
        "state": active.machine.state,
        "consolidation_high": None if consolidation is None else consolidation.high,
        "consolidation_low": None if consolidation is None else consolidation.low,
        "invalidation": invalidation,
    }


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
    result = run_replay(frames, params=params, as_of=clock, symbol=symbol)
    issues = tuple(result.data_issues)
    bar_stamp = _stamp(result.last_decision_time)
    existing = _decision_on_bar(result, bar_stamp)
    if existing is not None:
        watch = str(existing.get("state") or "QUALIFIED")
        return LiveEvaluation(
            trading_decision=existing,
            watch_state=watch,
            data_issues=issues,
        )
    scored = _watch_scored(
        active=result.end_active,
        trend=result.end_trend,
        decision_time=bar_stamp,
        symbol=symbol,
    )
    reason = _reason_for_state(str(scored.get("state") or "NO_SETUP"))
    decision = build_trend_consolidation_decision(
        symbol=symbol,
        scored=scored,
        reasons=[reason],
    )
    return LiveEvaluation(
        trading_decision=decision,
        watch_state=str(scored.get("state") or "NO_SETUP"),
        data_issues=issues,
    )