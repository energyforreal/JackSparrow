"""TCP coordinator: advance lifecycle on closed candles."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

import pandas as pd
import structlog

from agent.strategy.contract import BAR_MINUTES, RESOLUTIONS
from agent.strategy.mtf_score import _closed_row, prepare_frame
from agent.strategy.tcp.brackets import compute_tcp_brackets
from agent.strategy.tcp.continuation_market import detect_impulse, detect_pullback
from agent.strategy.tcp.contract import (
    ACTIVE_TCP_STATES,
    SetupKind,
    TERMINAL_TCP_STATES,
    TcpDirection,
    TcpParams,
    TcpSetup,
    TcpState,
    ZoneIntegrity,
    append_decision_event,
    build_tcp_decision_payload,
)
from agent.strategy.tcp.setup_outcome_store import record_setup_outcome
from agent.strategy.tcp.helpers import bar_close_time, closed_rows_through, row_atr
from agent.strategy.tcp.params import (
    TcpSessionConfig,
    tcp_params_from_settings,
    tcp_session_from_settings,
)
from agent.strategy.tcp.persistence import clear_setup, load_setup, save_setup
from agent.strategy.tcp.candlestick_detector import detect_candle_confirmation
from agent.strategy.tcp.contract import PatternHit
from agent.strategy.tcp.tcp_consolidation import detect_consolidation
from agent.strategy.tcp.tcp_detector import TrendResult, detect_4h_trend, trend_invalidated
from agent.strategy.tcp.tcp_entry import (
    BreakoutResult,
    evaluate_breakout,
    evaluate_retest,
)
from agent.strategy.tcp.tcp_state import (
    expire_setup,
    invalidate_setup,
    mark_breakout_failed,
    new_setup_id,
    setup_expired,
)
from agent.strategy.tcp.tcp_zones import (
    TcpZone,
    build_zones,
    chart_level_zones,
    pattern_range_zone,
    resolve_setup_zone,
    select_zone,
    select_zone_relevant,
)
from agent.strategy.tcp.zone_lifecycle import ZoneLifecycleRegistry
from agent.strategy.tcp.dashboard import build_tcp_dashboard

logger = structlog.get_logger()

_CONSOLIDATION_QUALIFIED_STATES = frozenset(
    {
        TcpState.CONSOLIDATION_DETECTED.value,
        TcpState.CANDLE_CONFIRMED.value,
        TcpState.BREAKOUT_CONFIRMED.value,
        TcpState.ENTRY_APPROVED.value,
    }
)


def _attach_tcp_dashboard(
    payload: dict[str, Any],
    setup: TcpSetup,
    *,
    params: Any,
    events: list[tuple[str, dict[str, Any]]],
    trend: TrendResult | None,
    price: float | None,
    atr_1h: float | None,
    consolidation_qualified: bool,
    retest_enabled: bool,
) -> dict[str, Any]:
    """Merge trading intelligence dashboard into an existing TCP payload."""
    dashboard = build_tcp_dashboard(
        setup,
        params=params,
        events=events,
        trend=trend,
        price=price,
        atr_1h=atr_1h,
        approved=bool(payload.get("approved")),
        consolidation_qualified=consolidation_qualified,
        breakout_detail=payload.get("breakout"),
        retest_enabled=retest_enabled,
        signal="HOLD",
        execution_authorized=False,
    )
    out = dict(payload)
    out["dashboard"] = dashboard
    return out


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


def _zone_wait_detail(
    zones: list[Any],
    *,
    direction: str,
    price: float,
    bar_low: float,
    bar_high: float,
    atr: float,
    row_1h: Mapping[str, Any] | None,
    row_4h: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Nearest same-direction zone and the chart's own support distance."""
    kind = "support" if direction == TcpDirection.LONG.value else "resistance"
    same = [zone for zone in zones if zone.kind == kind]

    def _distance(zone: Any) -> float:
        if zone.low <= price <= zone.high:
            return 0.0
        return min(abs(price - zone.low), abs(price - zone.high))

    nearest = min(same, key=_distance) if same else None
    detail: dict[str, Any] = {
        "price": price,
        "bar_low": bar_low,
        "bar_high": bar_high,
        "atr_1h": atr,
        "zone_count": len(same),
    }
    if nearest is not None:
        detail["nearest_id"] = nearest.zone_id
        detail["nearest_low"] = nearest.low
        detail["nearest_high"] = nearest.high
        detail["distance"] = _distance(nearest)
    for label, row, key in (
        ("1h", row_1h, "dist_to_support_atr" if kind == "support" else "dist_to_resistance_atr"),
        ("4h", row_4h, "dist_to_support_atr" if kind == "support" else "dist_to_resistance_atr"),
    ):
        if row is None:
            continue
        try:
            detail[f"chart_dist_{label}"] = float(row.get(key) or 0.0)
        except (TypeError, ValueError):
            detail[f"chart_dist_{label}"] = None
    return detail


def _approach_range(
    row_5m: Mapping[str, Any],
    row_15m: Mapping[str, Any] | None,
    row_1h: Mapping[str, Any] | None,
) -> tuple[float, float]:
    """Union of the latest 5m, 15m, and 1h candle ranges."""
    lows = [float(row_5m["low"])]
    highs = [float(row_5m["high"])]
    for row in (row_15m, row_1h):
        if row is None:
            continue
        lows.append(float(row["low"]))
        highs.append(float(row["high"]))
    return min(lows), max(highs)


def _primary_invalidation(setup: TcpSetup | None) -> float | None:
    if setup is None or not isinstance(setup.primary_pattern, dict):
        return None
    raw = setup.primary_pattern.get("invalidation_price")
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0.0 else None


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


def _advance_clock(
    decision_time: pd.Timestamp,
    as_of: datetime | pd.Timestamp | None,
) -> datetime:
    """Wall clock for live; bar decision time when replaying with ``as_of``."""
    if as_of is not None:
        now = decision_time.to_pydatetime()
        if now.tzinfo is None:
            return now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


class TcpStateEngine:
    """Deterministic TCP lifecycle engine (live and backtest)."""

    def __init__(self) -> None:
        self._analysis: dict[str, pd.DataFrame] | None = None
        self._zone_registry = ZoneLifecycleRegistry()
        self._zone_selection_detail: dict[str, Any] = {}

    async def advance(
        self,
        *,
        symbol: str,
        frames: Mapping[str, pd.DataFrame],
        as_of: datetime | pd.Timestamp | None = None,
        interval: str | None = None,
        setup_override: TcpSetup | None = None,
        params: TcpParams | None = None,
        session: TcpSessionConfig | None = None,
        prepared_frames: bool = False,
    ) -> TcpAdvanceResult:
        """Advance TCP state using only bars closed at or before ``as_of``."""
        if session is not None:
            params = session.params
            retest_enabled = session.retest_entry_enabled
            persistence_enabled = session.persistence_enabled
        else:
            params = params or tcp_params_from_settings()
            live = tcp_session_from_settings()
            retest_enabled = live.retest_entry_enabled
            persistence_enabled = live.persistence_enabled
        if prepared_frames:
            analysis = {name: frames[name] for name in RESOLUTIONS}
        else:
            analysis = {name: prepare_frame(frames[name]) for name in RESOLUTIONS}
        self._analysis = analysis
        five = analysis["5m"]
        if five.empty:
            empty = TcpSetup(setup_id="", symbol=symbol, direction="")
            empty_payload = build_tcp_decision_payload(
                empty,
                approved=False,
                trend_valid=False,
                consolidation_qualified=False,
                breakout_bar_closed=False,
                entry_mode=params.entry_mode,
            )
            empty_payload = _attach_tcp_dashboard(
                empty_payload,
                empty,
                params=params,
                events=[],
                trend=None,
                price=None,
                atr_1h=None,
                consolidation_qualified=False,
                retest_enabled=retest_enabled,
            )
            return TcpAdvanceResult(setup=None, payload=empty_payload)
        if as_of is not None:
            decision_time = pd.Timestamp(as_of)
        else:
            opened = pd.Timestamp(five["time"].iloc[-1])
            decision_time = opened + pd.Timedelta(minutes=BAR_MINUTES["5m"])
        if decision_time.tzinfo is None:
            decision_time = decision_time.tz_localize("UTC")
        else:
            decision_time = decision_time.tz_convert("UTC")
        now = _advance_clock(decision_time, as_of)
        row_5m = _closed_row(five, "5m", decision_time)
        if row_5m is None:
            empty = TcpSetup(setup_id="", symbol=symbol, direction="")
            none_payload = build_tcp_decision_payload(
                empty,
                approved=False,
                trend_valid=False,
                consolidation_qualified=False,
                breakout_bar_closed=False,
                entry_mode=params.entry_mode,
            )
            none_payload = _attach_tcp_dashboard(
                none_payload,
                empty,
                params=params,
                events=[],
                trend=None,
                price=None,
                atr_1h=None,
                consolidation_qualified=False,
                retest_enabled=retest_enabled,
            )
            return TcpAdvanceResult(setup=None, payload=none_payload)
        bar5_open = pd.Timestamp(row_5m["time"])
        bar5_close = bar_close_time(bar5_open, "5m")
        bar5_stamp = bar5_close.isoformat()
        setup = setup_override
        if setup is None and persistence_enabled:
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
            payload = _attach_tcp_dashboard(
                payload,
                setup,
                params=params,
                events=[],
                trend=None,
                price=float(row_5m["close"]),
                atr_1h=None,
                consolidation_qualified=setup.state in _CONSOLIDATION_QUALIFIED_STATES,
                retest_enabled=retest_enabled,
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
        row_15m = _closed_row(analysis["15m"], "15m", decision_time)
        trend = detect_4h_trend(
            closed_4h,
            row_4h,
            params,
            context_rows={"1h": row_1h, "15m": row_15m},
            context_frames={"1h": closed_1h, "15m": closed_15m},
        )
        zones = build_zones(closed_1h, params, timeframe="1h") if not closed_1h.empty else []
        zones.extend(chart_level_zones(row_1h, "1h", params))
        zones.extend(chart_level_zones(row_4h, "4h", params))
        pattern_direction = trend.bias or (setup.direction if setup else "")
        if pattern_direction:
            for timeframe, pattern_frame, pattern_row in (
                ("15m", closed_15m, row_15m),
                ("1h", closed_1h, row_1h),
            ):
                pattern_zone = pattern_range_zone(
                    pattern_frame,
                    pattern_row,
                    timeframe=timeframe,
                    direction=pattern_direction,
                    params=params,
                )
                if pattern_zone is not None:
                    zones.append(pattern_zone)
        zones.sort(key=lambda zone: zone.score, reverse=True)
        price = float(row_5m["close"])
        approach_low, approach_high = _approach_range(row_5m, row_15m, row_1h)
        atr_1h = row_atr(row_1h) if row_1h is not None else row_atr(row_5m)
        atr_5m = row_atr(row_5m)
        atr_15m = row_atr(row_15m) if row_15m is not None else row_atr(row_5m)
        zones = [self._zone_registry.apply_zone(z) for z in zones]
        if row_1h is not None and atr_1h > 0:
            close_1h = float(row_1h["close"])
            refreshed: list[TcpZone] = []
            for zone in zones:
                if zone.timeframe in {"1h", "4h"}:
                    state = self._zone_registry.update_on_1h_close(
                        zone,
                        close=close_1h,
                        buffer_atr=params.breakout_buffer_atr,
                        atr=atr_1h,
                    )
                    refreshed.append(replace(zone, integrity=state))
                else:
                    refreshed.append(zone)
            zones = refreshed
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
                    ema_required=False,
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
                primary_dict = (
                    trend.primary_pattern.to_dict()
                    if trend.primary_pattern is not None
                    else None
                )
                setup = TcpSetup(
                    setup_id=new_setup_id(symbol, trend.bias, trend.bar_timestamp),
                    symbol=symbol.upper(),
                    direction=trend.bias,
                    setup_kind=SetupKind.TREND_CONTINUATION.value,
                    state=TcpState.TREND_IDENTIFIED.value,
                    trend_bar_timestamp=trend.bar_timestamp,
                    trend_bias=trend.bias,
                    trend_source=trend.source,
                    trend_patterns=list(trend.patterns),
                    primary_pattern=primary_dict,
                    continuation_ema_aligned=bool(trend.continuation_ema_aligned),
                    expiry_timestamp=expiry.isoformat(),
                )
                events.append(
                    (
                        "tcp_trend_identified",
                        {
                            "setup_id": setup.setup_id,
                            "bias": trend.bias,
                            "source": trend.source or "",
                            "patterns": list(trend.patterns),
                        },
                    )
                )
            else:
                events.append(
                    (
                        "tcp_trend_absent",
                        {
                            "reason": trend.invalidation or "no_primary_chart_pattern",
                            "patterns": list(trend.patterns),
                        },
                    )
                )
        if setup and setup.state == TcpState.TREND_IDENTIFIED.value:
            pat_low = pat_high = None
            if isinstance(setup.primary_pattern, dict):
                pat_low = setup.primary_pattern.get("boundary_low")
                pat_high = setup.primary_pattern.get("boundary_high")
            sel = select_zone_relevant(
                zones,
                setup.direction,
                price,
                atr_1h,
                params,
                bar_low=approach_low,
                bar_high=approach_high,
                pattern_low=float(pat_low) if pat_low is not None else None,
                pattern_high=float(pat_high) if pat_high is not None else None,
            )
            zone = sel.zone
            self._zone_selection_detail = {
                "rejected": list(sel.rejected),
                "relevance": sel.relevance_score,
            }
            if zone is not None:
                setup.state = TcpState.ZONE_APPROACHED.value
                setup.zone_id = zone.zone_id
                setup.zone_low = zone.low
                setup.zone_high = zone.high
                setup.zone_version = zone.zone_version
                setup.zone_integrity = zone.integrity
                setup.location_class = zone.provenance.upper()
                append_decision_event(
                    setup,
                    "L2",
                    "zone_selected",
                    zone_id=zone.zone_id,
                    relevance=sel.relevance_score,
                )
                events.append(
                    ("tcp_zone_approached", {"setup_id": setup.setup_id, "zone_id": zone.zone_id})
                )
            else:
                events.append(
                    (
                        "tcp_zone_waiting",
                        _zone_wait_detail(
                            zones,
                            direction=setup.direction,
                            price=price,
                            bar_low=approach_low,
                            bar_high=approach_high,
                            atr=atr_1h,
                            row_1h=row_1h,
                            row_4h=row_4h,
                        ),
                    )
                )
        if setup and setup.state == TcpState.ZONE_APPROACHED.value and row_4h is not None:
            z = next((z for z in zones if z.zone_id == setup.zone_id), None)
            if z is None:
                zone = select_zone(
                    zones,
                    setup.direction,
                    price,
                    atr_1h,
                    params,
                    bar_low=approach_low,
                    bar_high=approach_high,
                )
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
                primary_hit: PatternHit | None = None
                if isinstance(setup.primary_pattern, dict):
                    primary_hit = PatternHit.from_dict(setup.primary_pattern)
                impulse = detect_impulse(
                    closed_15m, direction=setup.direction, atr=atr_15m, params=params
                )
                pullback = detect_pullback(
                    closed_15m,
                    direction=setup.direction,
                    atr=atr_15m,
                    params=params,
                    impulse=impulse,
                )
                prior_pullback = bool(setup.pullback_detected)
                setup.impulse_detected = impulse.detected
                setup.impulse_magnitude_atr = impulse.magnitude_atr
                setup.pullback_detected = pullback.detected
                setup.pullback_depth_atr = pullback.depth_atr
                if pullback.detected and not prior_pullback:
                    events.append(
                        (
                            "tcp_pullback_detected",
                            {
                                "setup_id": setup.setup_id,
                                "depth_atr": pullback.depth_atr,
                            },
                        )
                    )
                if z is not None:
                    self._zone_registry.register_5m_interaction(z.zone_id)
                if setup.zone_integrity == ZoneIntegrity.BROKEN.value:
                    setup = invalidate_setup(setup, "zone_structurally_broken")
                    events.append(
                        (
                            "tcp_setup_invalidated",
                            {
                                "setup_id": setup.setup_id,
                                "reason": "zone_structurally_broken",
                            },
                        )
                    )
                    record_setup_outcome(setup)
                    await clear_setup(symbol)
                elif setup.state == TcpState.ZONE_APPROACHED.value:
                    cons = detect_consolidation(
                        closed_15m,
                        zone=z,
                        atr_15m=atr_15m,
                        params=params,
                        primary_pattern=primary_hit,
                        setup_direction=setup.direction,
                        impulse=impulse,
                        pullback=pullback,
                    )
                    if cons.qualified:
                        setup.state = TcpState.CONSOLIDATION_DETECTED.value
                        setup.consolidation_tier = cons.tier
                        setup.consolidation_high = cons.high
                        setup.consolidation_low = cons.low
                        setup.consolidation_start = cons.start_time
                        setup.consolidation_end = cons.end_time
                        setup.consolidation_patterns = list(cons.patterns)
                        setup.candle_confirmed = False
                        append_decision_event(
                            setup,
                            "L4",
                            "consolidation_detected",
                            tier=cons.tier,
                            range_atr=cons.range_atr,
                        )
                        events.append(
                            (
                                "tcp_consolidation_detected",
                                {
                                    "setup_id": setup.setup_id,
                                    "range_atr": cons.range_atr,
                                    "patterns": list(cons.patterns),
                                    "tier": cons.tier,
                                },
                            )
                        )
                        if primary_hit is not None:
                            events.append(
                                (
                                    "tcp_pattern_detected",
                                    {
                                        "setup_id": setup.setup_id,
                                        "pattern": primary_hit.name,
                                        "timeframe": primary_hit.timeframe,
                                    },
                                )
                            )
                    else:
                        events.append(
                            (
                                "tcp_consolidation_waiting",
                                {
                                    "setup_id": setup.setup_id,
                                    "reason": cons.reason or "compression_failed",
                                    "range_atr": cons.range_atr,
                                    "patterns": list(cons.patterns),
                                },
                            )
                        )
        breakout: BreakoutResult | None = None
        if (
            setup
            and setup.state == TcpState.RETEST_WAIT.value
            and (interval is None or interval == "5m")
        ):
            boundary = float(
                setup.breakout_boundary
                or setup.entry_price
                or setup.consolidation_high
                or 0.0
            )
            if setup.direction == TcpDirection.SHORT.value:
                boundary = float(
                    setup.breakout_boundary
                    or setup.entry_price
                    or setup.consolidation_low
                    or 0.0
                )
            retest = evaluate_retest(
                row_5m,
                direction=setup.direction,
                breakout_boundary=boundary,
                atr_5m=atr_5m,
                params=params,
            )
            if retest.qualified:
                brackets = compute_tcp_brackets(
                    direction=setup.direction,
                    entry=retest.entry_price,
                    consolidation_high=float(setup.consolidation_high or 0.0),
                    consolidation_low=float(setup.consolidation_low or 0.0),
                    atr_5m=atr_5m,
                    params=params,
                    zones=zones,
                    invalidation_price=_primary_invalidation(setup),
                )
                if brackets.valid:
                    setup.state = TcpState.RETEST_CONFIRMED.value
                    setup.entry_price = brackets.entry
                    setup.stop_loss = brackets.stop_loss
                    setup.take_profit = brackets.take_profit
                    events.append(
                        (
                            "tcp_retest_confirmed",
                            {"setup_id": setup.setup_id, "boundary": boundary},
                        )
                    )
                else:
                    setup = invalidate_setup(setup, brackets.reason or "invalid_brackets")
            else:
                events.append(
                    (
                        "tcp_retest_waiting",
                        {
                            "setup_id": setup.setup_id,
                            "reason": retest.reason or "retest_pending",
                        },
                    )
                )
        elif (
            setup
            and setup.state
            in {
                TcpState.CONSOLIDATION_DETECTED.value,
                TcpState.CANDLE_CONFIRMED.value,
            }
            and (interval is None or interval == "5m")
        ):
            if params.require_candle_confirm and not setup.candle_confirmed:
                dist_zone = 99.0
                if row_1h is not None:
                    if setup.direction == TcpDirection.LONG.value:
                        dist_zone = float(row_1h.get("dist_to_support_atr") or 99.0)
                    else:
                        dist_zone = float(row_1h.get("dist_to_resistance_atr") or 99.0)
                bias_4h = float(row_4h.get("structure_bias") or 0.0) if row_4h is not None else 0.0
                vol_base_c = float(five.iloc[-40:]["volume"].mean()) if len(five) >= 5 else 1.0
                vol_ratio_c = float(row_5m.get("volume") or 0.0) / vol_base_c if vol_base_c > 0 else 1.0
                candle = detect_candle_confirmation(
                    five,
                    row_5m,
                    direction=setup.direction,
                    dist_to_zone_atr=dist_zone,
                    structure_bias=bias_4h,
                    volume_ratio=vol_ratio_c,
                    min_score=params.candle_confirm_min_score,
                    candle_geometry_gate=params.candle_geometry_gate,
                )
                if candle.qualified and candle.pattern_name:
                    setup.candle_confirmed = True
                    setup.confirmation_candles = list(setup.confirmation_candles or [])
                    if candle.pattern_name not in setup.confirmation_candles:
                        setup.confirmation_candles.append(candle.pattern_name)
                    setup.state = TcpState.CANDLE_CONFIRMED.value
                    events.append(
                        (
                            "tcp_candle_confirmed",
                            {
                                "setup_id": setup.setup_id,
                                "pattern": candle.pattern_name,
                                "score": candle.score,
                            },
                        )
                    )
                else:
                    events.append(
                        (
                            "tcp_candle_waiting",
                            {
                                "setup_id": setup.setup_id,
                                "reason": candle.reason or "no_confirming_candle",
                                "score": candle.score,
                            },
                        )
                    )
            candle_ready = not params.require_candle_confirm or setup.candle_confirmed
            vol_base = float(five.iloc[-40:]["volume"].mean())
            breakout = (
                evaluate_breakout(
                    row_5m,
                    direction=setup.direction,
                    consolidation_high=float(setup.consolidation_high or 0.0),
                    consolidation_low=float(setup.consolidation_low or 0.0),
                    atr_5m=atr_5m,
                    params=params,
                    volume_baseline=vol_base,
                )
                if candle_ready
                else None
            )
            if breakout and breakout.qualified:
                brackets = compute_tcp_brackets(
                    direction=setup.direction,
                    entry=breakout.close,
                    consolidation_high=float(setup.consolidation_high or 0.0),
                    consolidation_low=float(setup.consolidation_low or 0.0),
                    atr_5m=atr_5m,
                    params=params,
                    zones=zones,
                    invalidation_price=_primary_invalidation(setup),
                )
                if brackets.valid:
                    setup.breakout_timestamp = breakout.bar_timestamp
                    setup.breakout_boundary = breakout.boundary
                    if retest_enabled:
                        setup.state = TcpState.RETEST_WAIT.value
                        events.append(
                            (
                                "tcp_retest_wait",
                                {
                                    "setup_id": setup.setup_id,
                                    "boundary": breakout.boundary,
                                },
                            )
                        )
                    else:
                        setup.state = TcpState.BREAKOUT_CONFIRMED.value
                        setup.entry_price = brackets.entry
                        setup.stop_loss = brackets.stop_loss
                        setup.take_profit = brackets.take_profit
                        events.append(
                            (
                                "tcp_breakout_confirmed",
                                {
                                    "setup_id": setup.setup_id,
                                    "extension_atr": breakout.extension_atr,
                                    "volume_ratio": breakout.volume_ratio,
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
            if persistence_enabled and setup_last.state in {s.value for s in ACTIVE_TCP_STATES}:
                await save_setup(setup_last)
            elif persistence_enabled and setup_last.state in {
                TcpState.EXPIRED.value,
                TcpState.INVALIDATED.value,
                TcpState.BREAKOUT_FAILED.value,
                TcpState.REJECTED.value,
                TcpState.CONSUMED.value,
            }:
                record_setup_outcome(setup_last)
                await clear_setup(symbol)
        for name, fields in events:
            logger.info(name, symbol=symbol, **fields)
        approved = bool(
            setup_last and setup_last.state == TcpState.ENTRY_APPROVED.value
        )
        setup_for_payload = setup_last or TcpSetup(setup_id="", symbol=symbol, direction="")
        payload = build_tcp_decision_payload(
            setup_for_payload,
            trend_reason="" if trend.valid else (trend.invalidation or "no_primary_chart_pattern"),
            continuation_ema_aligned=bool(
                setup_for_payload.continuation_ema_aligned or trend.continuation_ema_aligned
            ),
            trend_patterns=list(trend.patterns) or list(setup_for_payload.trend_patterns or []),
            trend_source=trend.source or setup_for_payload.trend_source,
            consolidation_patterns=list(setup_for_payload.consolidation_patterns or []),
            require_candle_confirm=params.require_candle_confirm,
            **_payload_kwargs(
                setup_for_payload,
                params=params,
                trend_valid=bool(setup_for_payload.trend_bias),
                consolidation_qualified=bool(
                    setup_last and setup_last.state in _CONSOLIDATION_QUALIFIED_STATES
                ),
                breakout_bar_closed=bool(
                    params.entry_mode == "breakout" and breakout and breakout.qualified
                ),
                breakout=breakout,
            ),
            zone_selection_detail=self._zone_selection_detail,
        )
        payload = _attach_tcp_dashboard(
            payload,
            setup_for_payload,
            params=params,
            events=events,
            trend=trend,
            price=price,
            atr_1h=atr_1h,
            consolidation_qualified=bool(
                setup_last and setup_last.state in _CONSOLIDATION_QUALIFIED_STATES
            ),
            retest_enabled=retest_enabled,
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