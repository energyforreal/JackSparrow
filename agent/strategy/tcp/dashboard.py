"""TCP trading intelligence dashboard payload for the frontend."""

from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from agent.strategy.tcp.contract import (
    TCP_SPEC_VERSION,
    TcpParams,
    TcpSetup,
    TcpState,
    tcp_setup_score_milestones,
    tcp_setup_strength,
)
from agent.strategy.tcp.tcp_detector import TrendResult

_MAX_DIAGNOSTIC_EVENTS = 12

_TCP_STATE_ORDER: tuple[str, ...] = (
    TcpState.TREND_IDENTIFIED.value,
    TcpState.ZONE_APPROACHED.value,
    TcpState.CONSOLIDATION_DETECTED.value,
    TcpState.CANDLE_CONFIRMED.value,
    TcpState.BREAKOUT_CONFIRMED.value,
    TcpState.RETEST_WAIT.value,
    TcpState.RETEST_CONFIRMED.value,
    TcpState.ENTRY_APPROVED.value,
)

_STAGE_KEYS: tuple[str, ...] = (
    "trend_4h",
    "zone_1h",
    "consolidation_15m",
    "candle_5m",
    "breakout_5m",
    "entry_approval",
)

# Index of the stage currently blocking progress (all lower indices are PASSED).
_STATE_TO_STAGE_INDEX: dict[str, int] = {
    TcpState.NO_SETUP.value: 0,
    TcpState.TREND_IDENTIFIED.value: 1,
    TcpState.ZONE_APPROACHED.value: 2,
    TcpState.CONSOLIDATION_DETECTED.value: 3,
    TcpState.CANDLE_CONFIRMED.value: 4,
    TcpState.BREAKOUT_CONFIRMED.value: 5,
    TcpState.RETEST_WAIT.value: 5,
    TcpState.RETEST_CONFIRMED.value: 5,
    TcpState.ENTRY_APPROVED.value: 6,
}

_TERMINAL_FAIL = frozenset(
    {
        TcpState.INVALIDATED.value,
        TcpState.EXPIRED.value,
        TcpState.BREAKOUT_FAILED.value,
        TcpState.REJECTED.value,
    }
)

_STAGE_LABELS: dict[str, str] = {
    "trend_4h": "4H trend identification",
    "zone_1h": "1H structural zone",
    "consolidation_15m": "15M consolidation",
    "candle_5m": "5M candlestick confirmation",
    "breakout_5m": "5M breakout confirmation",
    "entry_approval": "Entry approval",
}


class TcpStageStatus(str, enum.Enum):
    PASSED = "PASSED"
    WAITING = "WAITING"
    BLOCKED = "BLOCKED"
    NOT_STARTED = "NOT_STARTED"
    INVALIDATED = "INVALIDATED"


def _utc_iso(when: datetime | None = None) -> str:
    stamp = when or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.isoformat()


def _float_or_none(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _events_index(events: Sequence[tuple[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, fields in events:
        if isinstance(fields, dict):
            out[name] = fields
    return out


def _state_index(state: str) -> int:
    return _STATE_TO_STAGE_INDEX.get(str(state or ""), -1)


def _setup_phase(state: str, *, invalidated: bool) -> str:
    if invalidated:
        return "invalidated"
    if state == TcpState.ENTRY_APPROVED.value:
        return "qualified"
    if state in {TcpState.NO_SETUP.value, ""}:
        return "idle"
    return "developing"


def _directional_context(setup: TcpSetup, trend: TrendResult | None) -> str:
    direction = str(setup.direction or "")
    patterns = list(setup.trend_patterns or [])
    if trend and trend.patterns:
        patterns = list(trend.patterns)
    if not direction and trend and trend.bias:
        direction = str(trend.bias)
    parts: list[str] = []
    if direction:
        parts.append(f"Potential {direction}")
    if patterns:
        label = patterns[0].replace("_", " ")
        if ":" in label:
            label = label.split(":", 1)[-1]
        parts.append(label)
    return " · ".join(parts) if parts else ""


def _stage_status(
    stage_index: int,
    current_index: int,
    *,
    invalidated: bool,
    fail_at_or_before: int | None,
) -> TcpStageStatus:
    if invalidated and fail_at_or_before is not None and stage_index <= fail_at_or_before:
        return TcpStageStatus.INVALIDATED
    if current_index >= 6:
        return TcpStageStatus.PASSED
    if stage_index < current_index:
        return TcpStageStatus.PASSED
    if stage_index == current_index:
        return TcpStageStatus.WAITING
    return TcpStageStatus.NOT_STARTED


def _trend_stage(
    setup: TcpSetup,
    trend: TrendResult | None,
    status: TcpStageStatus,
    evaluated_at: str,
) -> dict[str, Any]:
    reason_code = "TREND_NOT_FOUND"
    message = "No qualifying 4H trend or primary chart pattern."
    observed: dict[str, Any] = {}
    required: dict[str, Any] = {"primary_pattern_required": True}
    next_action = "WAIT_FOR_TREND"
    if status == TcpStageStatus.PASSED:
        reason_code = "TREND_IDENTIFIED"
        message = "Descending or ascending structure identified on 4H."
        if setup.trend_bias:
            message = f"Direction: {setup.trend_bias}."
        next_action = "PROCEED_TO_ZONE"
    patterns = list(setup.trend_patterns or [])
    if trend and trend.patterns:
        patterns = list(trend.patterns)
    if patterns:
        observed["patterns"] = patterns
    if setup.trend_bias:
        observed["bias"] = setup.trend_bias
    if trend and trend.invalidation and status != TcpStageStatus.PASSED:
        reason_code = str(trend.invalidation).upper()
        message = str(trend.invalidation).replace("_", " ")
        observed["invalidation"] = trend.invalidation
    return {
        "key": "trend_4h",
        "label": _STAGE_LABELS["trend_4h"],
        "status": status.value,
        "reason_code": reason_code,
        "message": message,
        "observed": observed,
        "required": required,
        "next_action": next_action,
        "evaluated_at": evaluated_at,
    }


def _zone_stage(
    setup: TcpSetup,
    params: TcpParams,
    status: TcpStageStatus,
    event_fields: Mapping[str, Any] | None,
    evaluated_at: str,
    atr_1h: float | None,
) -> dict[str, Any]:
    reason_code = "ZONE_NOT_APPROACHED"
    message = "Price has not reached the structural zone proximity band."
    observed: dict[str, Any] = {}
    required = {"max_distance_atr": params.zone_proximity_atr}
    next_action = "WAIT_FOR_ZONE_APPROACH"
    if status == TcpStageStatus.PASSED and setup.zone_id:
        reason_code = "ZONE_APPROACHED"
        message = "Price approached the monitored structural zone."
        next_action = "WAIT_FOR_CONSOLIDATION"
        observed["zone_low"] = setup.zone_low
        observed["zone_high"] = setup.zone_high
        observed["zone_id"] = setup.zone_id
    elif event_fields:
        if event_fields.get("price") is not None:
            observed["price"] = _float_or_none(event_fields.get("price"))
        if event_fields.get("nearest_low") is not None:
            observed["nearest_zone_low"] = _float_or_none(event_fields.get("nearest_low"))
        if event_fields.get("nearest_high") is not None:
            observed["nearest_zone_high"] = _float_or_none(event_fields.get("nearest_high"))
        if event_fields.get("distance") is not None:
            observed["distance"] = _float_or_none(event_fields.get("distance"))
        if event_fields.get("zone_count") is not None:
            observed["zone_count"] = event_fields.get("zone_count")
        for chart_key in ("chart_dist_1h", "chart_dist_4h"):
            if chart_key in event_fields:
                observed[chart_key] = _float_or_none(event_fields.get(chart_key))
        dist = _float_or_none(event_fields.get("distance"))
        if dist is not None and atr_1h is not None and atr_1h > 0:
            observed["distance_atr"] = round(dist / atr_1h, 4)
        elif dist is not None:
            observed["distance_atr"] = None
    return {
        "key": "zone_1h",
        "label": _STAGE_LABELS["zone_1h"],
        "status": status.value,
        "reason_code": reason_code,
        "message": message,
        "observed": observed,
        "required": required,
        "next_action": next_action,
        "evaluated_at": evaluated_at,
    }


def _consolidation_stage(
    setup: TcpSetup,
    params: TcpParams,
    status: TcpStageStatus,
    event_fields: Mapping[str, Any] | None,
    evaluated_at: str,
    consolidation_qualified: bool,
) -> dict[str, Any]:
    reason_code = "CONSOLIDATION_NOT_STARTED"
    message = "Awaiting a qualifying 15M consolidation pattern."
    observed: dict[str, Any] = {}
    required = {
        "max_range_atr": params.consolidation_range_atr_max * params.consolidation_range_mult,
        "min_bars": params.consolidation_bars,
    }
    next_action = "WAIT_FOR_CONSOLIDATION"
    if status == TcpStageStatus.PASSED or consolidation_qualified:
        reason_code = "CONSOLIDATION_QUALIFIED"
        message = "Consolidation range qualifies at the setup location."
        next_action = "WAIT_FOR_CANDLE_CONFIRM"
        if setup.consolidation_low is not None:
            observed["low"] = setup.consolidation_low
        if setup.consolidation_high is not None:
            observed["high"] = setup.consolidation_high
        if setup.consolidation_patterns:
            observed["patterns"] = list(setup.consolidation_patterns)
    elif event_fields:
        reason_raw = str(event_fields.get("reason") or "compression_failed")
        reason_code = reason_raw.upper()
        message = reason_raw.replace("_", " ")
        if event_fields.get("range_atr") is not None:
            observed["range_atr"] = _float_or_none(event_fields.get("range_atr"))
        if event_fields.get("patterns"):
            observed["patterns"] = list(event_fields["patterns"])
    return {
        "key": "consolidation_15m",
        "label": _STAGE_LABELS["consolidation_15m"],
        "status": status.value,
        "reason_code": reason_code,
        "message": message,
        "observed": observed,
        "required": required,
        "next_action": next_action,
        "evaluated_at": evaluated_at,
    }


def _candle_stage(
    setup: TcpSetup,
    params: TcpParams,
    status: TcpStageStatus,
    event_fields: Mapping[str, Any] | None,
    evaluated_at: str,
) -> dict[str, Any]:
    if not params.require_candle_confirm:
        return {
            "key": "candle_5m",
            "label": _STAGE_LABELS["candle_5m"],
            "status": TcpStageStatus.NOT_STARTED.value,
            "reason_code": "CANDLE_CONFIRM_OPTIONAL",
            "message": "Candle confirmation disabled in strategy parameters.",
            "observed": {},
            "required": {},
            "next_action": "SKIP_TO_BREAKOUT",
            "evaluated_at": evaluated_at,
        }
    reason_code = "CANDLE_NOT_CONFIRMED"
    message = "Awaiting bearish or bullish confirmation at the setup location."
    observed: dict[str, Any] = {}
    required = {"min_score": params.candle_confirm_min_score}
    next_action = "WAIT_FOR_CANDLE_CONFIRM"
    if setup.candle_confirmed:
        reason_code = "CANDLE_CONFIRMED"
        message = "Confirming candlestick pattern detected on 5M."
        next_action = "WAIT_FOR_BREAKOUT"
        if setup.confirmation_candles:
            observed["patterns"] = list(setup.confirmation_candles)
    elif event_fields:
        reason_raw = str(event_fields.get("reason") or "no_confirming_candle")
        reason_code = reason_raw.upper()
        message = reason_raw.replace("_", " ")
        score = _float_or_none(event_fields.get("score"))
        if score is not None:
            observed["score"] = score
    return {
        "key": "candle_5m",
        "label": _STAGE_LABELS["candle_5m"],
        "status": status.value,
        "reason_code": reason_code,
        "message": message,
        "observed": observed,
        "required": required,
        "next_action": next_action,
        "evaluated_at": evaluated_at,
    }


def _breakout_stage(
    setup: TcpSetup,
    params: TcpParams,
    status: TcpStageStatus,
    event_fields: Mapping[str, Any] | None,
    breakout_detail: Mapping[str, Any] | None,
    evaluated_at: str,
    retest_enabled: bool,
) -> dict[str, Any]:
    reason_code = "BREAKOUT_NOT_TRIGGERED"
    message = "Awaiting confirmed close beyond the breakout boundary."
    observed: dict[str, Any] = {}
    required = {
        "buffer_atr": params.breakout_buffer_atr,
        "max_extension_atr": params.breakout_max_extension_atr,
    }
    next_action = "WAIT_FOR_BREAKOUT"
    state = str(setup.state or "")
    if state in {
        TcpState.BREAKOUT_CONFIRMED.value,
        TcpState.RETEST_WAIT.value,
        TcpState.RETEST_CONFIRMED.value,
        TcpState.ENTRY_APPROVED.value,
    }:
        reason_code = "BREAKOUT_CONFIRMED"
        message = "Breakout confirmed on a closed 5M candle."
        next_action = "WAIT_FOR_ENTRY_APPROVAL" if retest_enabled else "WAIT_FOR_ENTRY_APPROVAL"
    if breakout_detail:
        for key in ("boundary", "close", "extension_atr", "volume_ratio", "bar_timestamp"):
            if breakout_detail.get(key) is not None:
                observed[key] = breakout_detail[key]
    if event_fields:
        for key in ("reason", "boundary", "extension_atr", "volume_ratio"):
            if key in event_fields:
                observed[key] = event_fields[key]
        if event_fields.get("reason"):
            reason_code = str(event_fields["reason"]).upper()
            message = str(event_fields["reason"]).replace("_", " ")
    return {
        "key": "breakout_5m",
        "label": _STAGE_LABELS["breakout_5m"],
        "status": status.value,
        "reason_code": reason_code,
        "message": message,
        "observed": observed,
        "required": required,
        "next_action": next_action,
        "evaluated_at": evaluated_at,
    }


def _entry_stage(
    setup: TcpSetup,
    *,
    approved: bool,
    status: TcpStageStatus,
    evaluated_at: str,
) -> dict[str, Any]:
    reason_code = "ENTRY_NOT_APPROVED"
    message = "Risk, stop-loss, and target validation required."
    observed: dict[str, Any] = {}
    if setup.entry_price is not None:
        observed["entry_price"] = setup.entry_price
    if setup.stop_loss is not None:
        observed["stop_loss"] = setup.stop_loss
    if setup.take_profit is not None:
        observed["take_profit"] = setup.take_profit
    if approved:
        reason_code = "ENTRY_APPROVED"
        message = "TCP entry conditions and risk brackets validated."
    return {
        "key": "entry_approval",
        "label": _STAGE_LABELS["entry_approval"],
        "status": status.value,
        "reason_code": reason_code,
        "message": message,
        "observed": observed,
        "required": {"risk_validation": True},
        "next_action": "EXECUTE_OR_HOLD" if approved else "WAIT_FOR_APPROVAL",
        "evaluated_at": evaluated_at,
    }


def _build_explanation(
    *,
    signal: str,
    setup: TcpSetup,
    pipeline: list[dict[str, Any]],
    invalidated: bool,
) -> dict[str, Any]:
    evidence: list[str] = []
    if setup.trend_bias and setup.state not in {TcpState.NO_SETUP.value, ""}:
        evidence.append(f"4H directional bias: {setup.trend_bias}.")
    if setup.trend_patterns:
        evidence.append(f"Chart patterns: {', '.join(setup.trend_patterns[:3])}.")
    outstanding: list[str] = []
    for stage in pipeline:
        st = stage.get("status")
        if st in {TcpStageStatus.WAITING.value, TcpStageStatus.BLOCKED.value}:
            outstanding.append(str(stage.get("message") or stage.get("label")))
        if st == TcpStageStatus.NOT_STARTED.value and not outstanding:
            outstanding.append(str(stage.get("message") or stage.get("label")))
            break
    decision = (
        "Setup invalidated; no trade is permitted."
        if invalidated
        else (
            "No trade is permitted until mandatory TCP conditions are satisfied."
            if signal == "HOLD"
            else "Entry conditions satisfied; execution subject to risk controls."
        )
    )
    title = f"{signal} — No entry" if signal == "HOLD" else f"{signal} — Entry context"
    human_parts = [title]
    if setup.direction and signal == "HOLD":
        human_parts.append(
            f"The system has identified a potential {setup.direction.lower()} market structure."
        )
    if outstanding:
        human_parts.append(f"Waiting for: {outstanding[0]}")
    return {
        "title": title,
        "signal": signal,
        "evidence": evidence,
        "outstanding_requirements": outstanding,
        "decision": decision,
        "human_summary": ". ".join(human_parts),
    }


def build_tcp_dashboard(
    setup: TcpSetup,
    *,
    params: TcpParams,
    events: Sequence[tuple[str, dict[str, Any]]],
    trend: TrendResult | None = None,
    price: float | None = None,
    atr_1h: float | None = None,
    approved: bool = False,
    consolidation_qualified: bool = False,
    breakout_detail: Mapping[str, Any] | None = None,
    retest_enabled: bool = False,
    signal: str = "HOLD",
    execution_authorized: bool = False,
    signal_confidence: float | None = None,
    confidence_qualified: bool = False,
    decision_id: str | None = None,
    evaluated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the nested ``dashboard`` object for ``tcp`` decision payloads."""
    evaluated = _utc_iso(evaluated_at)
    state = str(setup.state or TcpState.NO_SETUP.value)
    invalidated = state in _TERMINAL_FAIL or bool(setup.invalidation_reason)
    current_index = _state_index(state)
    if invalidated and state in _TERMINAL_FAIL:
        current_index = min(current_index, 5)
    ev_map = _events_index(events)

    fail_at: int | None = current_index if invalidated else None

    stages_status: list[TcpStageStatus] = []
    for idx in range(len(_STAGE_KEYS)):
        stages_status.append(
            _stage_status(idx, current_index, invalidated=invalidated, fail_at_or_before=fail_at)
        )

    zone_event = ev_map.get("tcp_zone_waiting")
    cons_event = ev_map.get("tcp_consolidation_waiting")
    candle_event = ev_map.get("tcp_candle_waiting")
    breakout_event = (
        ev_map.get("tcp_breakout_waiting")
        or ev_map.get("tcp_retest_waiting")
        or ev_map.get("tcp_retest_wait")
    )

    pipeline = [
        _trend_stage(setup, trend, stages_status[0], evaluated),
        _zone_stage(setup, params, stages_status[1], zone_event, evaluated, atr_1h),
        _consolidation_stage(
            setup, params, stages_status[2], cons_event, evaluated, consolidation_qualified
        ),
        _candle_stage(setup, params, stages_status[3], candle_event, evaluated),
        _breakout_stage(
            setup,
            params,
            stages_status[4],
            breakout_event,
            breakout_detail,
            evaluated,
            retest_enabled,
        ),
        _entry_stage(setup, approved=approved, status=stages_status[5], evaluated_at=evaluated),
    ]

    next_code = "NONE"
    next_message = "All mandatory stages passed."
    for stage in pipeline:
        if stage["status"] not in {TcpStageStatus.PASSED.value}:
            next_code = str(stage.get("next_action") or stage.get("reason_code"))
            next_message = str(stage.get("message") or stage.get("label"))
            break

    points = tcp_setup_strength(state)
    explanation = _build_explanation(
        signal=signal, setup=setup, pipeline=pipeline, invalidated=invalidated
    )

    conf_label = "Qualified" if confidence_qualified else "Not qualified"
    if signal_confidence is not None and confidence_qualified:
        conf_label = f"{signal_confidence:.0f}%"

    last_events = [
        {"name": name, "fields": dict(fields)}
        for name, fields in list(events)[-_MAX_DIAGNOSTIC_EVENTS:]
    ]

    return {
        "market": {
            "symbol": setup.symbol,
            "price": price,
            "evaluated_at": evaluated,
        },
        "decision_summary": {
            "signal": signal,
            "setup_phase": _setup_phase(state, invalidated=invalidated),
            "directional_context": _directional_context(setup, trend),
            "entry_eligible": approved,
            "execution_authorized": execution_authorized,
        },
        "setup_score": {
            "points": points,
            "maximum": 100.0,
            "source": "tcp_lifecycle",
            "milestones": tcp_setup_score_milestones(),
            "state": state,
        },
        "signal_confidence": {
            "value": signal_confidence,
            "qualified": confidence_qualified,
            "label": conf_label,
        },
        "pipeline": pipeline,
        "next_expected_event": {
            "code": next_code,
            "message": next_message,
        },
        "explanation": explanation,
        "diagnostics": {
            "setup_id": setup.setup_id or None,
            "decision_id": decision_id,
            "spec_version": TCP_SPEC_VERSION,
            "invalidation_reason": setup.invalidation_reason,
            "last_events": last_events,
        },
    }


def decision_explanation_from_dashboard(dashboard: Mapping[str, Any]) -> dict[str, Any]:
    """Expose explanation dict for trading_decision.decision_explanation."""
    explanation = dashboard.get("explanation")
    if isinstance(explanation, dict):
        return dict(explanation)
    return {}


def refresh_tcp_dashboard_decision_fields(
    dashboard: Mapping[str, Any],
    *,
    signal: str,
    execution_authorized: bool,
    confidence: float | None,
    confidence_qualified: bool,
    decision_id: str | None,
    approved: bool,
    setup: TcpSetup | None = None,
) -> dict[str, Any]:
    """Update dashboard after algorithmic scoring without re-running the engine."""
    out = dict(dashboard)
    summary = dict(out.get("decision_summary") or {})
    summary["signal"] = signal
    summary["entry_eligible"] = approved
    summary["execution_authorized"] = execution_authorized
    out["decision_summary"] = summary

    conf = dict(out.get("signal_confidence") or {})
    conf["value"] = confidence
    conf["qualified"] = confidence_qualified
    conf_label = "Qualified" if confidence_qualified else "Not qualified"
    if confidence is not None and confidence_qualified:
        conf_label = f"{confidence * 100:.0f}%" if confidence <= 1.0 else f"{confidence:.0f}%"
    conf["label"] = conf_label
    out["signal_confidence"] = conf

    diag = dict(out.get("diagnostics") or {})
    if decision_id:
        diag["decision_id"] = decision_id
    out["diagnostics"] = diag

    pipeline = out.get("pipeline")
    invalidated = False
    if setup is not None:
        state = str(setup.state or "")
        invalidated = state in _TERMINAL_FAIL or bool(setup.invalidation_reason)
    if isinstance(pipeline, list) and setup is not None:
        out["explanation"] = _build_explanation(
            signal=signal,
            setup=setup,
            pipeline=pipeline,
            invalidated=invalidated,
        )
    return out


def enrich_tcp_payload_decision(
    tcp_payload: Mapping[str, Any],
    *,
    signal: str,
    execution_authorized: bool,
    confidence: float | None,
    confidence_qualified: bool,
    decision_id: str | None,
    setup: TcpSetup | None = None,
) -> dict[str, Any]:
    """Return tcp payload with refreshed dashboard and optional setup context."""
    tcp = dict(tcp_payload)
    dash = tcp.get("dashboard")
    if not isinstance(dash, dict):
        return tcp
    tcp["dashboard"] = refresh_tcp_dashboard_decision_fields(
        dash,
        signal=signal,
        execution_authorized=execution_authorized,
        confidence=confidence,
        confidence_qualified=confidence_qualified,
        decision_id=decision_id,
        approved=bool(tcp.get("approved")),
        setup=setup,
    )
    return tcp