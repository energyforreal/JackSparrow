"""Eligibility checks for algorithmic entries.

Scoring and classification stay in the multi-timeframe scorer. This policy
decides whether a scored algorithmic signal may continue to portfolio and
risk checks. It does not apply transformer confidence floors, feature-dict
filters, or the algorithmic order flag. Risk approval and
``algorithmic_order_block`` stay downstream.
"""

from __future__ import annotations

from typing import Any

from agent.strategy.contract import ALGO_DECISION_PATH, ALGO_QUALIFIED_SCORE

_ENTRY_SIGNALS = frozenset({"BUY", "STRONG_BUY", "SELL", "STRONG_SELL"})
_EMPTY_INVALIDATION = frozenset({"", "none", "null"})
_SCORING_PATHS = frozenset({ALGO_DECISION_PATH})


def _invalidation_text(value: object) -> str:
    """Return the first non-empty invalidation code."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        for item in value:
            text = _invalidation_text(item)
            if text:
                return text
        return ""
    text = str(value).strip()
    if text.lower() in _EMPTY_INVALIDATION:
        return ""
    return text


def _bracket_reject(
    signal: str,
    entry_price: Any,
    stop_loss: Any,
    take_profit: Any,
) -> str | None:
    """Reject when stop and target are missing or on the wrong side of price."""
    side = "buy" if signal in ("BUY", "STRONG_BUY") else "sell"
    try:
        price = float(entry_price)
        stop = float(stop_loss)
        take = float(take_profit)
    except (TypeError, ValueError):
        return "algorithmic_invalid_brackets"
    if price <= 0.0 or stop <= 0.0 or take <= 0.0:
        return "algorithmic_invalid_brackets"
    if side == "buy" and not (stop < price < take):
        return "algorithmic_invalid_brackets"
    if side == "sell" and not (take < price < stop):
        return "algorithmic_invalid_brackets"
    return None


def validate_tcp_entry(
    tcp: object,
    *,
    signal: str | None = None,
    direction: str | None = None,
) -> tuple[bool, str]:
    """Fail-closed TCP metadata checks for order submission."""
    if not isinstance(tcp, dict):
        return False, "tcp_metadata_missing"
    if tcp.get("approved") is not True:
        return False, "tcp_not_approved"
    entry_mode = str(tcp.get("entry_mode") or "breakout").strip().lower()
    allowed_states = frozenset({"ENTRY_APPROVED"})
    if entry_mode == "consolidation":
        allowed_states = frozenset({"CONSOLIDATION_ENTRY_READY", "ENTRY_APPROVED"})
    if tcp.get("state") not in allowed_states:
        return False, "tcp_state_not_entry_approved"
    if not tcp.get("setup_id"):
        return False, "tcp_setup_id_missing"
    tcp_dir = str(tcp.get("direction") or "")
    side = str(direction or "").upper()
    if tcp_dir and side:
        if tcp_dir == "LONG" and side not in ("BUY", "STRONG_BUY"):
            return False, "tcp_direction_mismatch"
        if tcp_dir == "SHORT" and side not in ("SELL", "STRONG_SELL"):
            return False, "tcp_direction_mismatch"
    if entry_mode == "consolidation":
        consolidation = tcp.get("consolidation")
        if not isinstance(consolidation, dict) or consolidation.get("qualified") is not True:
            return False, "tcp_consolidation_not_qualified"
    elif tcp.get("breakout_bar_closed") is not True:
        return False, "tcp_breakout_not_closed"
    if str(tcp.get("spec_version") or "") == "tcp-v2":
        primary = tcp.get("primary_pattern")
        if not isinstance(primary, dict) or not primary.get("name"):
            return False, "tcp_primary_pattern_missing"
        if entry_mode == "breakout" and tcp.get("candle_confirmed") is not True:
            require = tcp.get("require_candle_confirm")
            if require is not False:
                return False, "tcp_candle_not_confirmed"
    stop = tcp.get("stop_loss")
    take = tcp.get("take_profit")
    if stop is None or take is None:
        return False, "tcp_brackets_missing"
    try:
        stop_f = float(stop)
        take_f = float(take)
    except (TypeError, ValueError):
        return False, "tcp_brackets_missing"
    if stop_f <= 0.0 or take_f <= 0.0:
        return False, "tcp_brackets_missing"
    entry = tcp.get("entry_price")
    if entry is not None and signal in _ENTRY_SIGNALS:
        bracket_reason = _bracket_reject(
            str(signal),
            entry,
            stop_f,
            take_f,
        )
        if bracket_reason:
            return False, "tcp_bracket_orientation"
    return True, "tcp_approved"


def algorithmic_entry_reject(
    *,
    decision_path: str | None,
    signal: str | None,
    algo_score: Any,
    algo_signal_validated: bool | None = None,
    invalidation: object = None,
    qualified_score: float = ALGO_QUALIFIED_SCORE,
    entry_price: float | None = None,
    stop_loss: float | None = None,
    take_profit: float | None = None,
    check_brackets: bool = False,
    tcp: dict | None = None,
    tcp_required: bool = False,
) -> str | None:
    """Return a reject reason, or ``None`` when the entry may continue."""
    if tcp_required:
        ok, reason = validate_tcp_entry(tcp, signal=signal)
        if not ok:
            return reason
        if check_brackets:
            return _bracket_reject(signal, entry_price, stop_loss, take_profit)
        return None
    if decision_path not in _SCORING_PATHS:
        return "invalid_decision_path"
    if signal not in _ENTRY_SIGNALS:
        return "invalid_signal"
    try:
        score = float(algo_score)
    except (TypeError, ValueError):
        return "below_algorithmic_threshold"
    floor = float(qualified_score)
    if score < floor:
        return "below_algorithmic_threshold"
    if _invalidation_text(invalidation):
        return "structural_invalidation"
    if algo_signal_validated is False:
        return "algorithmic_signal_not_validated"
    if check_brackets:
        return _bracket_reject(signal, entry_price, stop_loss, take_profit)
    return None
