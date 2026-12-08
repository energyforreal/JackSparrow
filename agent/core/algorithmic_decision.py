"""Algorithmic decision path. No model registry and no order placement.

Orders stay in the execution engine and remain blocked unless
``ALGORITHMIC_ORDERS_ENABLED`` is true.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Mapping

import pandas as pd
import structlog

from agent.core.config import settings
from agent.events.schemas import PolicyVerdict
from agent.strategy.contract import ALGO_DECISION_PATH, RESOLUTIONS
from agent.strategy.decision_contract import build_algorithmic_decision
from agent.strategy.mtf_score import score_frames
from agent.strategy.tcp.contract import (
    TcpDirection,
    TcpState,
    build_tcp_decision_payload,
    tcp_mtf_ready_state,
    tcp_setup_strength,
)
from agent.strategy.tcp.engine import TcpStateEngine
from agent.strategy.tcp.persistence import save_setup

logger = structlog.get_logger()

_CANDLE_PLAN = (
    ("5m", 300, 400),
    ("15m", 900, 300),
    ("1h", 3600, 250),
    ("4h", 14_400, 220),
)

_tcp_engine = TcpStateEngine()


def _reason_codes(scored: Mapping[str, Any]) -> list[str]:
    quality = str(scored.get("quality") or "none")
    if quality == "high":
        codes = ["algorithmic_high_quality"]
    elif quality == "qualified":
        codes = ["algorithmic_qualified"]
    else:
        codes = ["algorithmic_hold"]
    invalidation = str(scored.get("invalidation") or "")
    if invalidation:
        codes.append(invalidation)
    return codes


def _tcp_hold_result(
    *,
    symbol: str,
    tcp_payload: dict[str, Any],
    setup: Any,
    t0: float,
    reason: str = "tcp_setup_incomplete",
) -> dict[str, Any]:
    """Decision payload when TCP has not approved an entry."""
    state = setup.state if setup else TcpState.NO_SETUP.value
    score = tcp_setup_strength(state)
    trend = tcp_payload.get("trend") if isinstance(tcp_payload, dict) else {}
    bias = ""
    pattern_names: list[str] = []
    trend_reason = ""
    if isinstance(trend, dict):
        bias = str(trend.get("bias") or "")
        raw_patterns = trend.get("patterns") or []
        if isinstance(raw_patterns, list):
            pattern_names = [str(name) for name in raw_patterns[:4]]
        trend_reason = str(trend.get("reason") or "")
    conclusion = f"tcp hold state={state}"
    if bias:
        conclusion += f" trend={bias}"
    if reason and reason not in {"tcp_setup_incomplete", "tcp_idempotent_bar"}:
        conclusion += f" reason={reason}"
    if pattern_names:
        conclusion += f" patterns={','.join(pattern_names)}"
    elif trend_reason:
        conclusion += f" reason={trend_reason}"
    trading_decision = {
        "decision_id": str(uuid.uuid4()),
        "decision_path": ALGO_DECISION_PATH,
        "symbol": symbol,
        "signal": "HOLD",
        "confidence": 0.0,
        "score": score,
        "score_maximum": 100.0,
        "state": state,
        "tcp": tcp_payload,
        "valid": False,
        "reasons": [reason],
        "risk": {"stop_loss": None, "take_profit": None, "position_size": 0.0},
        "execution_authorized": False,
    }
    verdict = PolicyVerdict(
        signal="HOLD",
        confidence=0.0,
        position_size=0.0,
        reason_codes=[reason, "tcp_hold"],
        adopted_ml_candidate=False,
    )
    market_context = {
        "decision_path": ALGO_DECISION_PATH,
        "tcp": tcp_payload,
        "algo_score": score,
        "algo_signal_validated": False,
        "execution_plan": {},
    }
    return {
        "symbol": symbol,
        "timestamp": datetime.now(timezone.utc),
        "error": None,
        "model_predictions": [],
        "market_context": market_context,
        "reasoning": {
            "chain_id": trading_decision["decision_id"],
            "steps": [{"step": "tcp_gate", "state": state, "score": score}],
            "conclusion": conclusion,
            "final_confidence": 0.0,
            "signal_strength": score / 100.0,
        },
        "decision": {
            "signal": "HOLD",
            "position_size": 0.0,
            "confidence": 0.0,
            "reasoning": reason,
            "policy_reason_codes": list(verdict.reason_codes),
        },
        "policy_verdict": verdict.model_dump(mode="json"),
        "trading_decision": trading_decision,
        "inference_latency_ms": (time.perf_counter() - t0) * 1000.0,
    }


def _apply_tcp_brackets(
    trading_decision: dict[str, Any],
    setup: Any,
    scored: Mapping[str, Any],
) -> dict[str, Any]:
    """Override generic ATR brackets with TCP consolidation-based levels."""
    if setup is None:
        return trading_decision
    entry = float(setup.entry_price or scored.get("entry_price") or scored.get("close") or 0.0)
    stop = setup.stop_loss
    take = setup.take_profit
    td = dict(trading_decision)
    td["entry"] = entry
    td["risk"] = {
        "stop_loss": stop,
        "take_profit": take,
        "position_size": 0.0,
    }
    entry_mode = str(getattr(settings, "tcp_entry_mode", "breakout") or "breakout").strip().lower()
    td["tcp"] = build_tcp_decision_payload(
        setup,
        approved=True,
        trend_valid=True,
        consolidation_qualified=True,
        breakout_bar_closed=entry_mode == "breakout",
        entry_mode=entry_mode,
    )
    td["state"] = setup.state
    stamp = setup.breakout_timestamp or setup.consolidation_end or ""
    td["decision_id"] = f"{setup.setup_id}:{stamp}"
    return td


async def load_algorithmic_frames(symbol: str) -> Dict[str, pd.DataFrame]:
    """Fetch closed Delta candles for the four algorithmic timeframes."""
    from agent.core.market_frames import _fetch_ohlcv_df, get_public_candle_client

    client = get_public_candle_client()
    frames: Dict[str, pd.DataFrame] = {}
    for resolution, bar_seconds, count in _CANDLE_PLAN:
        frames[resolution] = await _fetch_ohlcv_df(
            client,
            symbol,
            resolution,
            bar_seconds,
            count,
        )
    return frames


async def evaluate_algorithmic_prediction(
    *,
    symbol: str,
    context: Dict[str, Any] | None,
    delta_client: Any,
    t0: float,
) -> Dict[str, Any]:
    """Score MTF structure; when TCP is enabled, gate entries on TCP approval."""
    _ = delta_client
    context = context or {}
    supplied = context.get("algo_frames")
    try:
        if isinstance(supplied, Mapping) and all(name in supplied for name in RESOLUTIONS):
            frames = {name: supplied[name] for name in RESOLUTIONS}
        else:
            frames = await load_algorithmic_frames(symbol)
        as_of = context.get("as_of") or datetime.now(timezone.utc)
    except Exception as exc:
        logger.error(
            "algorithmic_decision_failed",
            symbol=symbol,
            error=str(exc),
            exc_info=True,
        )
        return {
            "symbol": symbol,
            "timestamp": datetime.now(timezone.utc),
            "error": str(exc),
            "error_code": "ALGORITHMIC_SCORE_FAILED",
            "decision": {"signal": "HOLD", "confidence": 0.0, "position_size": 0.0},
        }

    tcp_enabled = bool(getattr(settings, "tcp_enabled", False))
    setup = None
    tcp_payload: dict[str, Any] = {}
    if tcp_enabled:
        tcp_result = await _tcp_engine.advance(
            symbol=symbol,
            frames=frames,
            as_of=as_of,
            interval=str(context.get("interval") or ""),
        )
        setup = tcp_result.setup
        tcp_payload = tcp_result.payload
        if tcp_result.idempotent_skip:
            return _tcp_hold_result(
                symbol=symbol,
                tcp_payload=tcp_payload,
                setup=setup,
                t0=t0,
                reason="tcp_idempotent_bar",
            )
        tcp_ready = tcp_mtf_ready_state(str(getattr(settings, "tcp_entry_mode", "breakout")))
        if not setup or setup.state != tcp_ready:
            return _tcp_hold_result(
                symbol=symbol,
                tcp_payload=tcp_payload,
                setup=setup,
                t0=t0,
            )

    try:
        scored = score_frames(
            frames,
            include_engine_a=bool(context.get("include_engine_a", False)),
            as_of=as_of,
            now=as_of,
        )
    except Exception as exc:
        logger.error(
            "algorithmic_decision_failed",
            symbol=symbol,
            error=str(exc),
            exc_info=True,
        )
        return {
            "symbol": symbol,
            "timestamp": datetime.now(timezone.utc),
            "error": str(exc),
            "error_code": "ALGORITHMIC_SCORE_FAILED",
            "decision": {"signal": "HOLD", "confidence": 0.0, "position_size": 0.0},
        }

    if tcp_enabled and setup:
        want_long = setup.direction == TcpDirection.LONG.value
        action = str(scored.get("action") or "")
        expected = "long" if want_long else "short"
        entry_mode = str(getattr(settings, "tcp_entry_mode", "breakout") or "breakout")
        if action in {"long", "short"} and action != expected:
            setup = _tcp_engine.mark_rejected(setup, "mtf_direction_mismatch")
            await save_setup(setup)
            tcp_payload = build_tcp_decision_payload(
                setup,
                approved=False,
                trend_valid=True,
                consolidation_qualified=True,
                breakout_bar_closed=entry_mode == "breakout",
                entry_mode=entry_mode,
            )
            return _tcp_hold_result(
                symbol=symbol,
                tcp_payload=tcp_payload,
                setup=setup,
                t0=t0,
                reason="mtf_direction_mismatch",
            )
        score_ready = action == expected and str(scored.get("quality") or "none") != "none"
        # Consolidation mode already required the 15m tag of support.
        # An abstaining score is not an opposing signal, so it must not cancel it.
        if not score_ready and entry_mode != "consolidation":
            long_score = scored.get("long_score")
            short_score = scored.get("short_score")
            return _tcp_hold_result(
                symbol=symbol,
                tcp_payload=tcp_payload,
                setup=setup,
                t0=t0,
                reason=(
                    "tcp_score_not_qualified "
                    f"action={action} long={long_score} short={short_score}"
                ),
            )
        setup = _tcp_engine.mark_entry_approved(setup)
        await save_setup(setup)

    signal = str(scored["signal"])
    if tcp_enabled and setup and setup.state == TcpState.ENTRY_APPROVED.value:
        signal = "BUY" if setup.direction == TcpDirection.LONG.value else "SELL"
    confidence = float(scored["confidence"])
    reasons = _reason_codes(scored)
    if tcp_enabled:
        reasons.append("tcp_entry_approved")
    trading_decision = build_algorithmic_decision(
        symbol=symbol,
        scored=scored,
        reasons=reasons,
    )
    if tcp_enabled and setup:
        trading_decision = _apply_tcp_brackets(trading_decision, setup, scored)
        if signal in ("BUY", "SELL"):
            trading_decision["signal"] = signal

    verdict = PolicyVerdict(
        signal=signal,
        confidence=confidence,
        position_size=0.0,
        reason_codes=reasons,
        adopted_ml_candidate=False,
    )
    chain_id = trading_decision["decision_id"]
    conclusion = (
        f"algorithmic {scored['quality']} {scored['action']} "
        f"score={scored['score']:.1f} invalidation={scored.get('invalidation') or 'none'}"
    )
    if tcp_enabled and setup:
        conclusion = f"tcp {setup.state} {conclusion}"
    execution_plan = {
        "atr_14": scored.get("atr"),
        "stop_loss": trading_decision["risk"].get("stop_loss"),
        "take_profit": trading_decision["risk"].get("take_profit"),
        "entry": trading_decision.get("entry"),
        "sl_tp_source": "tcp" if tcp_enabled and setup else "algorithmic",
    }
    market_context = {
        "decision_path": ALGO_DECISION_PATH,
        "closed_bar_index": scored.get("bar_index"),
        "features": {"atr_14": scored.get("atr")},
        "algo_score": scored.get("score"),
        "algo_quality": scored.get("quality"),
        "algo_components": scored.get("components"),
        "invalidation": scored.get("invalidation"),
        "algo_signal_validated": scored.get("action") in ("long", "short")
        and (not tcp_enabled or (setup and setup.state == TcpState.ENTRY_APPROVED.value)),
        "candle_timestamp": scored.get("decision_time"),
        "timeframes": trading_decision["market_context"],
        "decision_id": trading_decision["decision_id"],
        "support_zones": trading_decision.get("support_zones") or [],
        "resistance_zones": trading_decision.get("resistance_zones") or [],
        "active_patterns": trading_decision.get("active_patterns") or [],
        "execution_plan": execution_plan,
        "tcp": trading_decision.get("tcp") if tcp_enabled else None,
    }
    result = {
        "symbol": symbol,
        "timestamp": datetime.now(timezone.utc),
        "error": None,
        "model_predictions": [],
        "market_context": market_context,
        "reasoning": {
            "chain_id": chain_id,
            "steps": [
                {
                    "step": "algorithmic_mtf_score",
                    "score": scored.get("score"),
                    "components": scored.get("components"),
                    "invalidation": scored.get("invalidation"),
                    "decision_id": trading_decision["decision_id"],
                }
            ],
            "conclusion": conclusion,
            "final_confidence": confidence,
            "signal_strength": confidence,
        },
        "decision": {
            "signal": signal,
            "position_size": 0.0,
            "confidence": confidence,
            "reasoning": conclusion,
            "policy_reason_codes": list(verdict.reason_codes),
        },
        "policy_verdict": verdict.model_dump(mode="json"),
        "trading_decision": trading_decision,
        "inference_latency_ms": (time.perf_counter() - t0) * 1000.0,
    }
    logger.info(
        "algorithmic_decision_complete",
        symbol=symbol,
        signal=signal,
        decision_id=trading_decision["decision_id"],
        score=scored.get("score"),
        quality=scored.get("quality"),
        invalidation=scored.get("invalidation"),
        decision_path=ALGO_DECISION_PATH,
        tcp_state=setup.state if setup else None,
    )
    return result