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
    TCP_SPEC_VERSION,
    TcpDirection,
    TcpSetup,
    TcpState,
    build_tcp_decision_payload,
    tcp_mtf_ready_state,
    tcp_setup_strength,
)
from agent.strategy.tcp.dashboard import (
    decision_explanation_from_dashboard,
    enrich_tcp_payload_decision,
)
from agent.strategy.tcp.engine import TcpStateEngine
from agent.strategy.tcp.params import TcpSessionConfig, tcp_params_hash, tcp_session_from_settings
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


def _tcp_mtf_gate_state(session: TcpSessionConfig | None = None) -> str:
    live = session or tcp_session_from_settings()
    return tcp_mtf_ready_state(
        "breakout",
        retest_enabled=live.retest_entry_enabled,
    )


def _tcp_allows_mtf_scoring(
    setup: Any,
    session: TcpSessionConfig | None = None,
) -> bool:
    """True when TCP has reached the gate for MTF scoring (including ENTRY_APPROVED)."""
    state = str(getattr(setup, "state", "") or "")
    if state == TcpState.ENTRY_APPROVED.value:
        return True
    return state == _tcp_mtf_gate_state(session)


def _tcp_signal_authority_active() -> bool:
    if not bool(getattr(settings, "tcp_enabled", False)):
        return False
    if bool(getattr(settings, "tcp_entries_required", False)):
        return True
    return bool(getattr(settings, "tcp_signal_authority", True))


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
    decision_id = str(uuid.uuid4())
    setup_obj = setup if isinstance(setup, TcpSetup) else None
    if isinstance(tcp_payload, dict):
        tcp_payload = enrich_tcp_payload_decision(
            tcp_payload,
            signal="HOLD",
            execution_authorized=False,
            confidence=0.0,
            confidence_qualified=False,
            decision_id=decision_id,
            setup=setup_obj,
        )
    explanation = decision_explanation_from_dashboard(
        (tcp_payload or {}).get("dashboard") if isinstance(tcp_payload, dict) else {}
    )
    trading_decision = {
        "decision_id": decision_id,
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
        "decision_explanation": explanation,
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
    prior_tcp = td.get("tcp")
    prior_dashboard = (
        prior_tcp.get("dashboard")
        if isinstance(prior_tcp, dict) and isinstance(prior_tcp.get("dashboard"), dict)
        else None
    )
    new_tcp = build_tcp_decision_payload(
        setup,
        approved=True,
        trend_valid=True,
        consolidation_qualified=True,
        breakout_bar_closed=True,
        entry_mode="breakout",
    )
    if prior_dashboard is not None:
        new_tcp["dashboard"] = prior_dashboard
    td["tcp"] = new_tcp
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
    tcp_session = tcp_session_from_settings() if tcp_enabled else None
    setup = None
    tcp_payload: dict[str, Any] = {}
    if tcp_enabled and tcp_session is not None:
        tcp_result = await _tcp_engine.advance(
            symbol=symbol,
            frames=frames,
            as_of=as_of,
            interval=str(context.get("interval") or ""),
            session=tcp_session,
        )
        setup = tcp_result.setup
        tcp_payload = tcp_result.payload
        if tcp_result.idempotent_skip:
            # Same 5m bar already processed: skip re-advancing TCP, but still score when
            # entry was approved so price-fluctuation retriggers can emit directional signals.
            if not (
                setup
                and setup.state == TcpState.ENTRY_APPROVED.value
                and _tcp_allows_mtf_scoring(setup, tcp_session)
            ):
                return _tcp_hold_result(
                    symbol=symbol,
                    tcp_payload=tcp_payload,
                    setup=setup,
                    t0=t0,
                    reason="tcp_idempotent_bar",
                )
        if not setup or not _tcp_allows_mtf_scoring(setup, tcp_session):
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

    if tcp_enabled and tcp_session and setup and setup.state == _tcp_mtf_gate_state(
        tcp_session
    ):
        setup = _tcp_engine.mark_entry_approved(setup)
        await save_setup(setup)
        prior_dashboard = (
            tcp_payload.get("dashboard")
            if isinstance(tcp_payload, dict) and isinstance(tcp_payload.get("dashboard"), dict)
            else None
        )
        tcp_payload = build_tcp_decision_payload(
            setup,
            approved=True,
            trend_valid=True,
            consolidation_qualified=True,
            breakout_bar_closed=True,
            entry_mode="breakout",
        )
        if prior_dashboard is not None:
            tcp_payload["dashboard"] = prior_dashboard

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
        if isinstance(trading_decision.get("tcp"), dict):
            setup_obj = setup if isinstance(setup, TcpSetup) else None
            final_signal = str(trading_decision.get("signal") or signal)
            conf_qualified = final_signal in {
                "BUY",
                "SELL",
                "STRONG_BUY",
                "STRONG_SELL",
            } and str(getattr(setup, "state", "")) == TcpState.ENTRY_APPROVED.value
            tcp_enriched = enrich_tcp_payload_decision(
                trading_decision["tcp"],
                signal=final_signal,
                execution_authorized=bool(
                    trading_decision.get("execution_authorized")
                ),
                confidence=confidence,
                confidence_qualified=conf_qualified,
                decision_id=str(trading_decision.get("decision_id") or ""),
                setup=setup_obj,
            )
            trading_decision["tcp"] = tcp_enriched
            trading_decision["decision_explanation"] = decision_explanation_from_dashboard(
                tcp_enriched.get("dashboard") or {}
            )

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
        "algo_signal_validated": (
            (setup and setup.state == TcpState.ENTRY_APPROVED.value and _tcp_signal_authority_active())
            or (
                scored.get("action") in ("long", "short")
                and (not tcp_enabled or (setup and setup.state == TcpState.ENTRY_APPROVED.value))
            )
        ),
        "tcp_authoritative": _tcp_signal_authority_active()
        and bool(setup and setup.state == TcpState.ENTRY_APPROVED.value),
        "candle_timestamp": scored.get("decision_time"),
        "timeframes": trading_decision["market_context"],
        "decision_id": trading_decision["decision_id"],
        "support_zones": trading_decision.get("support_zones") or [],
        "resistance_zones": trading_decision.get("resistance_zones") or [],
        "active_patterns": trading_decision.get("active_patterns") or [],
        "execution_plan": execution_plan,
        "tcp": trading_decision.get("tcp") if tcp_enabled else None,
        "tcp_config": (
            {
                "strategy_version": TCP_SPEC_VERSION,
                "config_source": "live_settings",
                "parameter_hash": tcp_params_hash(tcp_session.params),
                "retest_entry_enabled": tcp_session.retest_entry_enabled,
            }
            if tcp_enabled and tcp_session is not None
            else None
        ),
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