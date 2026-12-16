"""TCP setup state machine transitions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from agent.strategy.tcp.contract import ACTIVE_TCP_STATES, TcpSetup, TcpState


def _parse_ts(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def setup_expired(setup: TcpSetup, *, now: datetime, ttl_hours: float) -> bool:
    if setup.state not in {s.value for s in ACTIVE_TCP_STATES}:
        return False
    expiry = _parse_ts(setup.expiry_timestamp)
    if expiry is not None and now >= expiry:
        return True
    trend_ts = _parse_ts(setup.trend_bar_timestamp)
    if trend_ts is not None and now - trend_ts > timedelta(hours=ttl_hours):
        return True
    return False


def new_setup_id(symbol: str, direction: str, trend_ts: str | None) -> str:
    stamp = (trend_ts or datetime.now(timezone.utc).isoformat())[:19].replace(":", "")
    safe_dir = str(direction or "NA").upper()[:5]
    return f"{symbol.upper()}-TC-{safe_dir}-{stamp}"


def expire_setup(setup: TcpSetup, reason: str = "max_age") -> TcpSetup:
    setup.state = TcpState.EXPIRED.value
    setup.invalidation_reason = reason
    return setup


def invalidate_setup(setup: TcpSetup, reason: str) -> TcpSetup:
    setup.state = TcpState.INVALIDATED.value
    setup.invalidation_reason = reason
    return setup


def mark_breakout_failed(setup: TcpSetup) -> TcpSetup:
    setup.state = TcpState.BREAKOUT_FAILED.value
    setup.invalidation_reason = "price_reentered_range"
    return setup


def mark_rejected(setup: TcpSetup, reason: str) -> TcpSetup:
    setup.state = TcpState.REJECTED.value
    setup.invalidation_reason = reason
    return setup


def mark_entry_approved(setup: TcpSetup) -> TcpSetup:
    setup.state = TcpState.ENTRY_APPROVED.value
    return setup


def mark_consumed(setup: TcpSetup) -> TcpSetup:
    setup.state = TcpState.CONSUMED.value
    return setup