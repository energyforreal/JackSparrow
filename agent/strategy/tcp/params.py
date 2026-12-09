"""Resolve TcpParams from application settings."""

from __future__ import annotations

from agent.core.config import settings
from agent.strategy.tcp.contract import TcpParams


def tcp_params_from_settings() -> TcpParams:
    """Build TcpParams from env-backed Settings."""
    mode = str(getattr(settings, "tcp_entry_mode", "breakout") or "breakout").strip().lower()
    if mode not in ("breakout", "consolidation"):
        mode = "breakout"
    require_candle = bool(getattr(settings, "tcp_require_candle_confirm", True))
    return TcpParams(
        adx_floor=float(getattr(settings, "tcp_adx_floor", 20.0) or 20.0),
        take_profit_r_multiple=float(
            getattr(settings, "tcp_take_profit_r", 2.0) or 2.0
        ),
        setup_ttl_hours=float(getattr(settings, "tcp_setup_ttl_hours", 48.0) or 48.0),
        entry_mode=mode,
        require_candle_confirm=require_candle,
    )