"""TCP stop-loss and take-profit from consolidation structure."""

from __future__ import annotations

from dataclasses import dataclass

from agent.strategy.tcp.contract import TcpDirection, TcpParams
from agent.strategy.tcp.tcp_zones import TcpZone, next_opposing_zone


@dataclass(frozen=True)
class TcpBrackets:
    """Entry-linked protective prices."""

    entry: float
    stop_loss: float
    take_profit: float
    valid: bool
    reason: str | None = None


def compute_tcp_brackets(
    *,
    direction: str,
    entry: float,
    consolidation_high: float,
    consolidation_low: float,
    atr_5m: float,
    params: TcpParams,
    zones: list[TcpZone],
    invalidation_price: float | None = None,
) -> TcpBrackets:
    """Place SL beyond consolidation; TP by R-multiple capped by opposing zone."""
    if atr_5m <= 0.0 or entry <= 0.0:
        return TcpBrackets(entry, 0.0, 0.0, False, "invalid_atr")
    buffer = params.stop_buffer_atr * atr_5m
    if direction == TcpDirection.LONG.value:
        # A 15m tag of 1h support can close under the 15m pattern low.
        # The stop then sits one ATR under that close, not above it.
        if entry > consolidation_low:
            stop = consolidation_low - buffer
        else:
            stop = entry - atr_5m
        risk = entry - stop
        if risk <= 0.0:
            return TcpBrackets(entry, stop, 0.0, False, "stop_too_wide")
        if risk / atr_5m > params.max_stop_atr:
            stop = entry - params.max_stop_atr * atr_5m
            risk = entry - stop
        if invalidation_price is not None and invalidation_price < entry:
            stop = min(stop, float(invalidation_price))
            risk = entry - stop
        take = entry + params.take_profit_r_multiple * risk
        opposing = next_opposing_zone(zones, direction, entry)
        if opposing is not None and take > opposing.low:
            room = opposing.low - entry
            if room < atr_5m:
                return TcpBrackets(entry, stop, take, False, "insufficient_tp_room")
            take = min(take, opposing.low)
        if not (stop < entry < take):
            return TcpBrackets(entry, stop, take, False, "bracket_orientation")
        return TcpBrackets(entry, stop, take, True, None)
    stop = consolidation_high + buffer
    if invalidation_price is not None and invalidation_price > entry:
        stop = max(stop, float(invalidation_price))
    risk = stop - entry
    if risk <= 0.0 or risk / atr_5m > params.max_stop_atr:
        return TcpBrackets(entry, stop, 0.0, False, "stop_too_wide")
    take = entry - params.take_profit_r_multiple * risk
    opposing = next_opposing_zone(zones, direction, entry)
    if opposing is not None and take < opposing.high:
        room = entry - opposing.high
        if room < params.take_profit_r_multiple * risk * 0.5:
            return TcpBrackets(entry, stop, take, False, "insufficient_tp_room")
        take = max(take, opposing.high)
    if not (take < entry < stop):
        return TcpBrackets(entry, stop, take, False, "bracket_orientation")
    return TcpBrackets(entry, stop, take, True, None)