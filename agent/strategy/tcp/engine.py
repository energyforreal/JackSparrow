"""TCP coordinator: advance lifecycle on closed candles."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

import pandas as pd
import structlog

from agent.strategy.contract import BAR_MINUTES, RESOLUTIONS
from agent.strategy.mtf_score import _closed_row, prepare_frame
from agent.strategy.tcp.brackets import compute_tcp_brackets
from agent.strategy.tcp.contract import (
    ACTIVE_TCP_STATES,
    TERMINAL_TCP_STATES,
    TcpDirection,
    TcpSetup,
    TcpState,
    build_tcp_decision_payload,
)
from agent.strategy.tcp.helpers import bar_close_time, closed_rows_through, row_atr
from agent.strategy.tcp.params import tcp_params_from_settings
from agent.strategy.tcp.persistence import clear_setup, load_setup, save_setup
from agent.strategy.tcp.tcp_consolidation import detect_consolidation
from agent.strategy.tcp.tcp_detector import TrendResult, detect_4h_trend, trend_invalidated
from agent.strategy.tcp.tcp_entry import (
    BreakoutResult,
    evaluate_breakout,
    evaluate_consolidation_entry,
)
from agent.strategy.tcp.tcp_state import (
    expire_setup,
    invalidate_setup,
    mark_breakout_failed,
    new_setup_id,
    setup_expired,
)
from agent.strategy.tcp.tcp_zones import build_zones, select_zone

logger = structlog.get_logger()

_CONSOLIDATION_QUALIFIED_STATES = frozenset(
    {
        TcpState.CONSOLIDATION_DETECTED.value,
        TcpState.CONSOLIDATION_ENTRY_READY.value,
        TcpState.BREAKOUT_CONFIRMED.value,
        TcpState.ENTRY_APPROVED.value,
    }
)


def _payload_kwargs(
    setup: TcpSetup,
    *,
    params: Any,
    trend_valid: bool,
    consolidation_qualified: bool,
    breakout_bar_closed: bool,
    breakout: BreakoutResult | None,
) -> dict[str, Any]:
    return {
        "approved": setup.state == TcpState.ENTRY_APPROVED.value,
        "trend_valid": trend_valid,
        "consolidation_qualified": consolidation_qualified,
        "breakout_bar_closed": breakout_bar_closed,
        "entry_mode": params.entry_mode,
        "breakout_detail": {
            "timeframe": "5m",
            "bar_timestamp": breakout.bar_timestamp if breakout else None,
            "boundary": breakout.boundary if breakout else None,
            "close": breakout.close if breakout else None,
            "volume_ratio": breakout.volume_ratio if breakout else None,
            "extension_atr": breakout.extension_atr if breakout else None,
            "bar_closed": True,
        },
    }


def _range_break_failed(
    setup: TcpSetup,
    close: float,
) -> bool:
    """True when price closed through the consolidation range against the setup."""
    low = float(setup.consolidation_low or 0.0)
    high = float(setup.consolidation_high or 0.0)
    if low <= 0.0 or high <= 0.0:
        return False
    if setup.direction == TcpDirection.LONG.value:
        return close < low
    return close > high


@dataclass
class TcpAdvanceResult:
    """Outcome of one advance step."""

    setup: TcpSetup | None
    payload: dict[str, Any]
    emit_entry: bool = False
    idempotent_skip: bool = False
    trend: TrendResult | None = None
    breakout: BreakoutResult | None = None
    zones_cache: list[Any] = field(default_factory=list)
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


class TcpStateEngine:
    """Deterministic TCP lifecycle engine (live and backtest)."""

    def __init__(self) -> None:
        self._analysis: dict[str, pd.DataFrame] | None = None

    async def advance(
        self,
        *,
        symbol: str,
        frames: Mapping[str, pd.DataFrame],
        as_of: datetime | pd.Timestamp | None = None,
        interval: str | None = None,
        setup_override: TcpSetup | None = None,
    ) -> TcpAdvanceResult:
        """Advance TCP state using only bars closed at or before ``as_of``."""
        params = tcp_params_from_settings()
        analysis = {name: prepare_frame(frames[name]) for name in RESOLUTIONS}
        self._analysis = analysis
        five = analysis["5m"]
        if five.empty:
            empty = TcpSetup(setup_id="", symbol=symbol, direction="")
            return TcpAdvanceResult(
                setup=None,
                payload=build_tcp_decision_payload(
                    empty,
                    approved=False,
                    trend_valid=False,
                    consolidation_qualified=False,
                    breakout_bar_closed=False,
                    entry_mode=params.entry_mode,
                ),
            )
        if as_of is not None:
            decision_time = pd.Timestamp(as_of)
        else:
            opened = pd.Timestamp(five["time"].iloc[-1])
            decision_time = opened + pd.Timedelta(minutes=BAR_MINUTES["5m"])
        if decision_time.tzinfo is None:
            decision_time = decision_time.tz_localize("UTC")
        else:
            decision_time = decision_time.tz_convert("UTC")
        now = datetime.now(timezone.utc)
        row_5m = _closed_row(five, "5m", decision_time)
        if row_5m is None:
            empty = TcpSetup(setup_id="", symbol=symbol, direction="")
            return TcpAdvanceResult(
                setup=None,
                payload=build_tcp_decision_payload(
                    empty,
                    approved=False,
                    trend_valid=False,
                    consolidation_qualified=False,
                    breakout_bar_closed=False,
                    entry_mode=params.entry_mode,
                ),
            )
        bar5_open = pd.Timestamp(row_5m["time"])
        bar5_close = bar_close_time(bar5_open, "5m")
        bar5_stamp = bar5_close.isoformat()
        setup = setup_override
        if setup is None:
            setup = await load_setup(symbol)
        events: list[tuple[str, dict[str, Any]]] = []
        if setup and setup.last_processed_5m_timestamp == bar5_stamp:
            payload = build_tcp_decision_payload(
                setup,
                **_payload_kwargs(
                    setup,
                    params=params,
                    trend_valid=bool(setup.trend_bias),
                    consolidation_qualified=setup.state in _CONSOLIDATION_QUALIFIED_STATES,
                    breakout_bar_closed=bool(setup.breakout_timestamp),
                    breakout=None,
                ),
            )
            return TcpAdvanceResult(
                setup=setup,
                payload=payload,
                emit_entry=setup.state == TcpState.ENTRY_APPROVED.value,
                idempotent_skip=True,
            )
        closed_4h = closed_rows_through(analysis["4h"], "4h", decision_time)
        closed_1h = closed_rows_through(analysis["1h"], "1h", decision_time)
        closed_15m = closed_rows_through(analysis["15m"], "15m", decision_time)
        row_4h = _closed_row(analysis["4h"], "4h", decision_time)
        row_1h = _closed_row(analysis["1h"], "1h", decision_time)
        trend = detect_4h_trend(closed_4h, row_4h, params)
        zones = build_zones(closed_1h, params) if not closed_1h.empty else []
        price = float(row_5m["close"])
        atr_1h = row_atr(row_1h) if row_1h is not None else row_atr(row_5m)
        atr_5m = row_atr(row_5m)
        if setup and setup.state in {s.value for s in TERMINAL_TCP_STATES}:
            setup = None
        if setup and setup_expired(setup, now=now, ttl_hours=params.setup_ttl_hours):
            setup = expire_setup(setup)
            events.append(("tcp_setup_expired", {"setup_id": setup.setup_id}))
            await clear_setup(symbol)
        if setup and setup.state in {s.value for s in ACTIVE_TCP_STATES}:
            if row_4h is not None and setup.trend_bias:
                inv = trend_invalidated(
                    row_4h,
                    "long" if setup.trend_bias == TcpDirection.LONG.value else "short",
                )
                if inv:
                    setup = invalidate_setup(setup, inv)
                    events.append(
                        ("tcp_setup_invalidated", {"setup_id": setup.setup_id, "reason": inv})
                    )
                    await clear_setup(symbol)
        if setup is None or setup.state == TcpState.NO_SETUP.value:
            if trend.valid and trend.bias:
                expiry = now + timedelta(hours=params.setup_ttl_hours)
                setup = TcpSetup(
                    setup_id=new_setup_id(symbol, trend.bias, trend.bar_timestamp),
                    symbol=symbol.upper(),
                    direction=trend.bias,
                    state=TcpState.TREND_IDENTIFIED.value,
                    trend_bar_timestamp=trend.bar_timestamp,
                    trend_bias=trend.bias,
                    expiry_timestamp=expiry.isoformat(),
                )
                events.append(
                    ("tcp_trend_identified", {"setup_id": setup.setup_id, "bias": trend.bias})
                )
        if setup and setup.state == TcpState.TREND_IDENTIFIED.value:
            zone = select_zone(zones, setup.direction, price, atr_1h, params)
            if zone is not None:
                setup.state = TcpState.ZONE_APPROACHED.value
                setup.zone_id = zone.zone_id
                setup.zone_low = zone.low
                setup.zone_high = zone.high
                events.append(
                    ("tcp_zone_approached", {"setup_id": setup.setup_id, "zone_id": zone.zone_id})
                )
        if setup and setup.state == TcpState.ZONE_APPROACHED.value and row_4h is not None:
            z = next((z for z in zones if z.zone_id == setup.zone_id), None)
            if z is None:
                zone = select_zone(zones, setup.direction, price, atr_1h, params)
                if zone is None:
                    setup = invalidate_setup(setup, "zone_lost")
                    events.append(("tcp_setup_invalidated", {"setup_id": setup.setup_id}))
                    await clear_setup(symbol)
                else:
                    setup.zone_id = zone.zone_id
                    setup.zone_low = zone.low
                    setup.zone_high = zone.high
                    z = zone
            if setup.state == TcpState.ZONE_APPROACHED.value and z is not None:
                cons = detect_consolidation(
                    closed_15m,
                    zone=z,
                    atr_15m=row_atr(_closed_row(analysis["15m"], "15m", decision_time) or row_5m),
                    params=params,
                )
                if cons.qualified:
                    setup.state = TcpState.CONSOLIDATION_DETECTED.value
                    setup.consolidation_high = cons.high
                    setup.consolidation_low = cons.low
                    setup.consolidation_start = cons.start_time
                    setup.consolidation_end = cons.end_time
                    events.append(
                        (
                            "tcp_consolidation_detected",
                            {"setup_id": setup.setup_id, "range_atr": cons.range_atr},
                        )
                    )
        breakout: BreakoutResult | None = None
        row_15m = _closed_row(analysis["15m"], "15m", decision_time)
        atr_15m = (
            row_atr(row_15m)
            if row_15m is not None
            else row_atr(_closed_row(analysis["15m"], "15m", decision_time) or row_5m)
        )
        zone_for_setup = (
            next((z for z in zones if z.zone_id == setup.zone_id), None) if setup else None
        )
        if (
            setup
            and setup.state == TcpState.CONSOLIDATION_ENTRY_READY.value
            and setup.consolidation_high
            and setup.consolidation_low
            and _range_break_failed(setup, float(row_5m["close"]))
        ):
            setup = mark_breakout_failed(setup)
            events.append(("tcp_breakout_failed", {"setup_id": setup.setup_id}))
        elif (
            setup
            and params.entry_mode == "consolidation"
            and setup.state == TcpState.CONSOLIDATION_DETECTED.value
            and row_15m is not None
            and zone_for_setup is not None
        ):
            cons_entry = evaluate_consolidation_entry(
                row_15m,
                direction=setup.direction,
                zone=zone_for_setup,
                consolidation_high=float(setup.consolidation_high or 0.0),
                consolidation_low=float(setup.consolidation_low or 0.0),
                atr_15m=atr_15m,
                params=params,
            )
            fail_reasons = {
                "below_consolidation_low",
                "above_consolidation_high",
            }
            if cons_entry.reason in fail_reasons:
                setup = mark_breakout_failed(setup)
                events.append(("tcp_breakout_failed", {"setup_id": setup.setup_id}))
            elif cons_entry.qualified:
                brackets = compute_tcp_brackets(
                    direction=setup.direction,
                    entry=cons_entry.entry_price,
                    consolidation_high=float(setup.consolidation_high or 0.0),
                    consolidation_low=float(setup.consolidation_low or 0.0),
                    atr_5m=atr_5m,
                    params=params,
                    zones=zones,
                )
                if brackets.valid:
                    setup.state = TcpState.CONSOLIDATION_ENTRY_READY.value
                    setup.entry_price = brackets.entry
                    setup.stop_loss = brackets.stop_loss
                    setup.take_profit = brackets.take_profit
                    setup.consolidation_end = cons_entry.bar_timestamp
                    events.append(
                        (
                            "tcp_consolidation_entry_ready",
                            {
                                "setup_id": setup.setup_id,
                                "entry": cons_entry.entry_price,
                            },
                        )
                    )
                else:
                    setup = invalidate_setup(setup, brackets.reason or "invalid_brackets")
                    events.append(("tcp_setup_invalidated", {"setup_id": setup.setup_id}))
        elif (
            setup
            and setup.state == TcpState.CONSOLIDATION_DETECTED.value
            and params.entry_mode == "breakout"
            and (interval is None or interval == "5m")
        ):
            vol_base = float(five.iloc[-40:]["volume"].mean())
            breakout = evaluate_breakout(
                row_5m,
                direction=setup.direction,
                consolidation_high=float(setup.consolidation_high or 0.0),
                consolidation_low=float(setup.consolidation_low or 0.0),
                atr_5m=atr_5m,
                params=params,
                volume_baseline=vol_base,
            )
            if breakout.qualified:
                brackets = compute_tcp_brackets(
                    direction=setup.direction,
                    entry=breakout.close,
                    consolidation_high=float(setup.consolidation_high or 0.0),
                    consolidation_low=float(setup.consolidation_low or 0.0),
                    atr_5m=atr_5m,
                    params=params,
                    zones=zones,
                )
                if brackets.valid:
                    setup.state = TcpState.BREAKOUT_CONFIRMED.value
                    setup.breakout_timestamp = breakout.bar_timestamp
                    setup.entry_price = brackets.entry
                    setup.stop_loss = brackets.stop_loss
                    setup.take_profit = brackets.take_profit
                    events.append(
                        (
                            "tcp_breakout_confirmed",
                            {
                                "setup_id": setup.setup_id,
                                "extension_atr": breakout.extension_atr,
                            },
                        )
                    )
                else:
                    setup = invalidate_setup(setup, brackets.reason or "invalid_brackets")
                    events.append(("tcp_setup_invalidated", {"setup_id": setup.setup_id}))
            elif setup.consolidation_high and setup.consolidation_low:
                if _range_break_failed(setup, float(row_5m["close"])):
                    setup = mark_breakout_failed(setup)
                    events.append(("tcp_breakout_failed", {"setup_id": setup.setup_id}))
        setup_last = setup
        if setup_last:
            setup_last.last_processed_5m_timestamp = bar5_stamp
            if setup_last.state in {s.value for s in ACTIVE_TCP_STATES}:
                await save_setup(setup_last)
            elif setup_last.state in {
                TcpState.EXPIRED.value,
                TcpState.INVALIDATED.value,
                TcpState.BREAKOUT_FAILED.value,
                TcpState.REJECTED.value,
                TcpState.CONSUMED.value,
            }:
                await clear_setup(symbol)
        for name, fields in events:
            logger.info(name, symbol=symbol, **fields)
        approved = bool(
            setup_last and setup_last.state == TcpState.ENTRY_APPROVED.value
        )
        setup_for_payload = setup_last or TcpSetup(setup_id="", symbol=symbol, direction="")
        payload = build_tcp_decision_payload(
            setup_for_payload,
            **_payload_kwargs(
                setup_for_payload,
                params=params,
                trend_valid=bool(trend.valid),
                consolidation_qualified=bool(
                    setup_last and setup_last.state in _CONSOLIDATION_QUALIFIED_STATES
                ),
                breakout_bar_closed=bool(
                    params.entry_mode == "breakout" and breakout and breakout.qualified
                ),
                breakout=breakout,
            ),
        )
        return TcpAdvanceResult(
            setup=setup_last,
            payload=payload,
            emit_entry=approved,
            trend=trend,
            breakout=breakout,
            zones_cache=zones,
            events=events,
        )

    def mark_entry_approved(self, setup: TcpSetup) -> TcpSetup:
        from agent.strategy.tcp.tcp_state import mark_entry_approved as _approve

        approved = _approve(setup)
        logger.info("tcp_entry_approved", setup_id=approved.setup_id, symbol=approved.symbol)
        return approved

    def mark_rejected(self, setup: TcpSetup, reason: str) -> TcpSetup:
        from agent.strategy.tcp.tcp_state import mark_rejected

        setup = mark_rejected(setup, reason)
        logger.info("tcp_entry_rejected", setup_id=setup.setup_id, reason=reason)
        return setup