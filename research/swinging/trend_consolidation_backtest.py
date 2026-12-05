"""Event-driven replay of the trend-consolidation breakout and retest study.

The replay steps closed 5-minute bars, updates one setup at a time, and
simulates a fill only after entry qualification. It does not place orders
and it does not modify the multi-timeframe scorer.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Mapping

import numpy as np
import pandas as pd
import structlog

from feature_store.transformer_btcusd.structure import add_market_structure_features
from research.swinging.breakout_detector import evaluate_breakout
from research.swinging.consolidation_detector import (
    VALID_BEARISH,
    VALID_BULLISH,
    best_window,
    freeze,
)
from research.swinging.contract import (
    BAR_MINUTES,
    FORBIDDEN_FEATURE_COLUMNS,
    RESOLUTIONS,
    SYMBOL,
)
from research.swinging.decision_contract import build_trend_consolidation_decision
from research.swinging.mtf_score import prepare_frame, score_frames
from research.swinging.outcomes import simulate_portfolio, simulate_setup
from research.swinging.quality import closed_bar_position, decision_data_issues, normalize_ohlcv
from research.swinging.retest_detector import (
    RETEST_CONFIRMED,
    RETEST_FAILED,
    evaluate_retest,
)
from research.swinging.splits import chronological_bounds
from research.swinging.trend_consolidation_params import (
    ENTRY_POLICIES,
    TrendConsolidationParams,
    management_mode,
    params_for_policy,
    resolve_params,
)
from research.swinging.trend_consolidation_score import propose_geometry, score_setup
from research.swinging.trend_consolidation_state import (
    BREAKOUT_CONFIRMED,
    BREAKOUT_PENDING,
    CONSOLIDATION_CONFIRMED,
    CONSOLIDATION_FORMING,
    ENTRY_QUALIFIED,
    EXPIRED,
    INVALIDATED,
    NO_SETUP,
    RETEST_CONFIRMED as RETEST_CONFIRMED_STATE,
    RETEST_PENDING,
    TRADE_CLOSED,
    TRADE_OPEN,
    TREND_CONFIRMED,
    SetupMachine,
    new_setup,
)
from research.swinging.trend_detector import (
    NOT_TRENDING,
    TREND_DOWN,
    TREND_INVALIDATED,
    TREND_UP,
    TrendReading,
    close_beyond_boundary,
    detect_trend,
    invalidation_boundary,
    trend_persists,
)

logger = structlog.get_logger(__name__)

_VALID = frozenset({VALID_BULLISH, VALID_BEARISH})
_STRUCTURE_COLUMNS = (
    "structure_bias",
    "last_bos_side",
    "last_choch_side",
    "bars_since_bos",
    "bars_since_choch",
    "support_price",
    "resistance_price",
)
_ABLATIONS = (
    "require_trend",
    "require_range_width",
    "require_atr_contraction",
    "require_bollinger",
    "require_volume_contraction",
    "require_breakout_confirmation",
    "require_retest",
    "require_candle_confirmation",
    "require_structural_stop",
    "require_risk_reward",
)


@dataclass
class _Active:
    """Working memory for the setup that is currently open."""

    machine: SetupMachine
    established: TrendReading | None = None
    consolidation: Any = None
    breakout: Any = None
    retest: Any = None
    retest_extreme: float | None = None
    breakout_close: pd.Timestamp | None = None
    bars_since_breakout: int = 0
    retest_tagged: bool = False
    bars_since_tag: int = 0
    forming_index: int | None = None
    level_held: bool = False


@dataclass
class ReplayResult:
    """Setups produced by one replay.

    Attributes:
        trades: One row per setup, with outcome columns when a trade was
            simulated.
        data_issues: Feed problems that blocked the replay.
        decisions: Structured decision objects. Size stays zero.
        end_active: Setup machine at the last processed 5m close.
        end_trend: Trend reading on that bar.
        last_decision_time: Close time of the last processed 5m bar.
        state_counts: Bars spent in each setup state. Diagnostic only.
    """

    trades: pd.DataFrame
    data_issues: list[str]
    decisions: list[dict[str, Any]]
    end_active: _Active | None = None
    end_trend: TrendReading | None = None
    last_decision_time: pd.Timestamp | None = None
    state_counts: dict[str, int] = field(default_factory=dict)


def claim_entry(setup_id: str, seen: set[str]) -> bool:
    """Accept an entry once per setup id.

    Args:
        setup_id: Setup identity.
        seen: Ids that have already qualified.

    Returns:
        True the first time ``setup_id`` is claimed.
    """
    if setup_id in seen:
        return False
    seen.add(setup_id)
    return True


def annotate_ohlcv(frame: pd.DataFrame, *, with_structure: bool = False) -> pd.DataFrame:
    """Add causal indicators that the detectors read, without overwriting them.

    Args:
        frame: OHLCV candles.
        with_structure: When true and structure columns are missing, compute
            the existing causal structure loop.

    Returns:
        Normalized frame with the indicator columns the detectors expect.
    """
    extra_names = [
        column
        for column in frame.columns
        if column not in ("time", "timestamp", "open", "high", "low", "close", "volume")
    ]
    saved = None
    if extra_names and "time" in frame.columns:
        saved = frame.loc[:, ["time", *extra_names]].copy()
        saved["time"] = pd.to_datetime(saved["time"], utc=True)
    out = normalize_ohlcv(frame)
    if out.empty:
        return out
    if saved is not None:
        saved = saved.drop_duplicates(subset="time", keep="last")
        out = out.merge(saved, on="time", how="left")
    close = out["close"].astype(float)
    high = out["high"].astype(float)
    low = out["low"].astype(float)
    if "ema_20" not in out.columns:
        out["ema_20"] = close.ewm(span=20, adjust=False).mean()
        out["ema_50"] = close.ewm(span=50, adjust=False).mean()
        out["ema_200"] = close.ewm(span=200, adjust=False).mean()
        out["ema_20_slope"] = out["ema_20"].diff().fillna(0.0)
    if "atr_14" not in out.columns:
        previous = close.shift(1)
        true_range = pd.concat(
            [(high - low), (high - previous).abs(), (low - previous).abs()],
            axis=1,
        ).max(axis=1)
        out["atr_14"] = true_range.rolling(14, min_periods=1).mean()
    if "plus_di" not in out.columns:
        up_move = high.diff()
        down_move = -low.diff()
        plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
        minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
        atr = out["atr_14"].replace(0.0, np.nan)
        out["plus_di"] = 100.0 * plus_dm.rolling(14, min_periods=1).mean() / atr
        out["minus_di"] = 100.0 * minus_dm.rolling(14, min_periods=1).mean() / atr
        out["plus_di"] = out["plus_di"].fillna(0.0)
        out["minus_di"] = out["minus_di"].fillna(0.0)
    if "adx_14" not in out.columns:
        plus_di = out["plus_di"]
        minus_di = out["minus_di"]
        dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
        out["adx_14"] = dx.rolling(14, min_periods=1).mean().fillna(0.0)
    if "bb_width" not in out.columns:
        mid = close.rolling(20, min_periods=1).mean()
        deviation = close.rolling(20, min_periods=1).std(ddof=0).fillna(0.0)
        out["bb_width"] = (4.0 * deviation) / mid.replace(0.0, np.nan)
        out["bb_width"] = out["bb_width"].replace([np.inf, -np.inf], np.nan).fillna(0.0)
    if with_structure and "structure_bias" not in out.columns:
        structured = add_market_structure_features(out)
        for column in _STRUCTURE_COLUMNS:
            if column in structured.columns:
                out[column] = structured[column].to_numpy()
    return out


def _prepare(frames: Mapping[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Normalize frames and attach structure, indicators, and pattern columns."""
    prepared: dict[str, pd.DataFrame] = {}
    for name in RESOLUTIONS:
        source = frames.get(name, pd.DataFrame())
        if source.empty:
            prepared[name] = source
            continue
        if name in ("5m", "15m"):
            prepared[name] = prepare_frame(normalize_ohlcv(source))
            continue
        needs_structure = name in ("1h", "4h") and "structure_bias" not in source.columns
        prepared[name] = annotate_ohlcv(source, with_structure=needs_structure)
    return prepared


def _closed_row(
    frame: pd.DataFrame,
    resolution: str,
    decision_time: pd.Timestamp,
) -> dict[str, Any]:
    position = closed_bar_position(frame, resolution, decision_time)
    if position is None:
        return {}
    row = frame.iloc[int(position)].to_dict()
    row["_position"] = int(position)
    return row


def _just_closed(frame: pd.DataFrame, resolution: str, decision_time: pd.Timestamp) -> int | None:
    position = closed_bar_position(frame, resolution, decision_time)
    if position is None:
        return None
    opened = pd.Timestamp(frame["time"].iloc[position])
    if opened.tzinfo is None:
        opened = opened.tz_localize("UTC")
    close_time = opened + pd.Timedelta(minutes=BAR_MINUTES[resolution])
    if close_time != decision_time:
        return None
    return int(position)


def _volume_baseline(frame: pd.DataFrame, index: int, lookback: int) -> float:
    start = max(0, index - lookback)
    window = frame.iloc[start:index]
    if window.empty:
        return float(frame["volume"].iloc[index])
    return float(pd.to_numeric(window["volume"], errors="coerce").mean())


def _reading_for_policy(
    h4: Mapping[str, Any],
    h1: Mapping[str, Any],
    params: TrendConsolidationParams,
) -> TrendReading:
    reading = detect_trend(h4, h1, params)
    if reading.state in (TREND_UP, TREND_DOWN) or params.require_trend:
        return reading
    if reading.invalidated or reading.structural_bias == 0.0:
        return reading
    direction = "long" if reading.structural_bias > 0.0 else "short"
    state = TREND_UP if direction == "long" else TREND_DOWN
    return replace(
        reading,
        state=state,
        direction=direction,
        aligned=True,
        strength=max(reading.strength, 0.5),
    )


def _structural_target(
    direction: str,
    entry: float,
    h1: Mapping[str, Any],
    h4: Mapping[str, Any],
) -> float | None:
    if direction == "long":
        levels = [
            float(row["resistance_price"])
            for row in (h1, h4)
            if row.get("resistance_price") is not None and float(row["resistance_price"]) > entry
        ]
        return min(levels) if levels else None
    levels = [
        float(row["support_price"])
        for row in (h1, h4)
        if row.get("support_price") is not None and float(row["support_price"]) < entry
    ]
    return max(levels) if levels else None


def _terminal(active: _Active, decision_time: pd.Timestamp, state: str, reason: str) -> None:
    if active.machine.state == state:
        return
    if state not in (INVALIDATED, EXPIRED):
        return
    try:
        active.machine.move(state, decision_time, reason)
    except ValueError:
        return
    if active.machine.state != NO_SETUP:
        active.machine.move(NO_SETUP, decision_time, "reset")


def _empty_result(issues: list[str]) -> ReplayResult:
    return ReplayResult(trades=pd.DataFrame(), data_issues=issues, decisions=[])


def run_replay(
    frames: Mapping[str, pd.DataFrame],
    params: TrendConsolidationParams | None = None,
    *,
    funding: pd.DataFrame | None = None,
    as_of: pd.Timestamp | None = None,
    symbol: str = SYMBOL,
) -> ReplayResult:
    """Replay the state machine on closed bars.

    Args:
        frames: OHLCV keyed by ``5m``, ``15m``, ``1h``, and ``4h``.
        params: Research thresholds.
        funding: Optional funding candles passed to the shared simulator.
        as_of: Ignore bars that close after this time. A forming last bar is
            not a signal.
        symbol: Instrument written onto the decision object.

    Returns:
        Trades, data issues, and decision objects. No order is authorized.
    """
    resolved = params if params is not None else resolve_params()
    issues = decision_data_issues(frames, now=None)
    if issues:
        logger.info("tcbr_replay_blocked", data_issues=issues)
        return _empty_result(issues)
    prepared = _prepare(frames)
    five = prepared["5m"]
    fifteen = prepared["15m"]
    if five.empty or fifteen.empty:
        return _empty_result(["missing_bars"])
    active: _Active | None = None
    records: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    seen: set[str] = set()
    busy_until: pd.Timestamp | None = None
    last_trend: TrendReading | None = None
    last_decision_time: pd.Timestamp | None = None
    state_counts: dict[str, int] = {}

    def _count(state: str) -> None:
        state_counts[state] = state_counts.get(state, 0) + 1
    limit = pd.Timestamp(as_of) if as_of is not None else None
    if limit is not None and limit.tzinfo is None:
        limit = limit.tz_localize("UTC")
    for index in range(len(five)):
        opened = pd.Timestamp(five["time"].iloc[index])
        if opened.tzinfo is None:
            opened = opened.tz_localize("UTC")
        decision_time = opened + pd.Timedelta(minutes=BAR_MINUTES["5m"])
        if limit is not None and decision_time > limit:
            break
        last_decision_time = decision_time
        if busy_until is not None and decision_time < busy_until:
            _count("TRADE_OPEN")
            continue
        if busy_until is not None and decision_time >= busy_until:
            busy_until = None
            active = None
        h4 = _closed_row(prepared["4h"], "4h", decision_time)
        h1 = _closed_row(prepared["1h"], "1h", decision_time)
        if not h4 or not h1:
            _count(NO_SETUP)
            continue
        trend = _reading_for_policy(h4, h1, resolved)
        last_trend = trend
        if active is None:
            if trend.state in (TREND_UP, TREND_DOWN):
                machine = new_setup(decision_time, trend.direction)
                machine.move(TREND_CONFIRMED, decision_time, "trend_confirmed")
                active = _Active(machine=machine, established=trend)
                _count(TREND_CONFIRMED)
            else:
                _count(NO_SETUP)
            continue
        if resolved.require_trend and active.established is not None:
            held = trend_persists(active.established, h4, h1, resolved)
            last_trend = held
            if held.state == TREND_INVALIDATED:
                reason = held.persistence or "trend_invalidated"
                _terminal(active, decision_time, INVALIDATED, reason)
                records.append(_record(active, held, None))
                active = None
                _count(INVALIDATED)
                continue
            trend = held
        elif resolved.require_trend and trend.state in (NOT_TRENDING, TREND_INVALIDATED):
            _terminal(active, decision_time, INVALIDATED, trend.state.lower())
            records.append(_record(active, trend, None))
            active = None
            _count(INVALIDATED)
            continue
        if trend.direction not in ("long", "short"):
            _count(active.machine.state)
            continue
        if trend.direction != active.machine.direction and active.machine.state == TREND_CONFIRMED:
            _terminal(active, decision_time, INVALIDATED, "direction_flip")
            records.append(_record(active, trend, None))
            active = None
            _count(INVALIDATED)
            continue
        fifteen_index = _just_closed(fifteen, "15m", decision_time)
        active = _advance(
            active,
            trend,
            fifteen,
            five,
            index,
            fifteen_index,
            decision_time,
            h1,
            h4,
            resolved,
            funding,
            seen,
            records,
            decisions,
            symbol,
        )
        closed_trade = (
            active is None
            and records
            and records[-1].get("simulated")
            and records[-1].get("exit_timestamp")
        )
        if closed_trade:
            busy_until = pd.Timestamp(records[-1]["exit_timestamp"])
            if busy_until.tzinfo is None:
                busy_until = busy_until.tz_localize("UTC")
        _count(NO_SETUP if active is None else active.machine.state)
    return ReplayResult(
        trades=pd.DataFrame(records),
        data_issues=[],
        decisions=decisions,
        end_active=active,
        end_trend=last_trend,
        last_decision_time=last_decision_time,
        state_counts=state_counts,
    )


def _advance(
    active: _Active,
    trend: TrendReading,
    fifteen: pd.DataFrame,
    five: pd.DataFrame,
    five_index: int,
    fifteen_index: int | None,
    decision_time: pd.Timestamp,
    h1: Mapping[str, Any],
    h4: Mapping[str, Any],
    params: TrendConsolidationParams,
    funding: pd.DataFrame | None,
    seen: set[str],
    records: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    symbol: str,
) -> _Active | None:
    state = active.machine.state
    if fifteen_index is not None and active.established is not None:
        close = float(fifteen["close"].iloc[fifteen_index])
        if _level_is_held(active, close) and close_beyond_boundary(active.established, close):
            _terminal(active, decision_time, INVALIDATED, "structural_break")
            records.append(_record(active, trend, None))
            return None
    if state in (TREND_CONFIRMED, CONSOLIDATION_FORMING) and fifteen_index is not None:
        _advance_consolidation(active, fifteen, fifteen_index, trend, decision_time, params)
    if active.machine.state == BREAKOUT_PENDING and fifteen_index is not None:
        _advance_breakout(active, fifteen, fifteen_index, trend, decision_time, params)
    if active.machine.state == BREAKOUT_CONFIRMED and not params.require_retest:
        _waive_retest(active, decision_time)
    if active.machine.state == RETEST_PENDING and params.require_retest:
        _advance_retest(active, five, five_index, trend, decision_time, params)
    if active.machine.state == RETEST_CONFIRMED_STATE:
        _qualify(
            active,
            trend,
            five,
            five_index,
            fifteen,
            fifteen_index,
            decision_time,
            h1,
            h4,
            params,
            funding,
            seen,
            records,
            decisions,
            symbol,
        )
        return None if active.machine.state in (NO_SETUP, TRADE_CLOSED) else active
    if active.machine.state in (INVALIDATED, EXPIRED, NO_SETUP):
        if active.machine.state != NO_SETUP:
            _terminal(active, decision_time, active.machine.state, "terminal")
        records.append(_record(active, trend, None))
        return None
    return active


def _level_is_held(active: _Active, close: float) -> bool:
    """Remember the first close that accepts the frozen zone.

    A long support can sit above the bars that are still climbing into it.
    Those closes are not a break. Once a close holds the safe side of the
    edge, a later close through that edge ends the setup.

    Args:
        active: Open setup. ``level_held`` is updated in place.
        close: Closed 15m price.

    Returns:
        True when this close, or an earlier one, has held the zone.
    """
    if active.level_held or active.established is None:
        return active.level_held
    edge = invalidation_boundary(active.established)
    if edge is None:
        return False
    if active.established.direction == "long" and close >= edge:
        active.level_held = True
    elif active.established.direction == "short" and close <= edge:
        active.level_held = True
    return active.level_held


def _advance_consolidation(
    active: _Active,
    fifteen: pd.DataFrame,
    index: int,
    trend: TrendReading,
    decision_time: pd.Timestamp,
    params: TrendConsolidationParams,
) -> None:
    forming_age = None if active.forming_index is None else index - active.forming_index
    if forming_age is not None and forming_age >= params.max_consolidation_bars:
        _terminal(active, decision_time, EXPIRED, "consolidation_expired")
        return
    reference = active.established if active.established is not None else trend
    candidate = best_window(
        fifteen,
        index,
        active.machine.direction,
        support=reference.support,
        resistance=reference.resistance,
        level_atr=reference.level_atr,
        params=params,
    )
    if candidate is None:
        return
    if candidate.classification in _VALID:
        if active.machine.state == TREND_CONFIRMED:
            active.machine.move(CONSOLIDATION_FORMING, decision_time, "range_developing")
        active.consolidation = freeze(candidate)
        active.machine.move(CONSOLIDATION_CONFIRMED, decision_time, "range_locked")
        active.machine.move(BREAKOUT_PENDING, decision_time, "watch_breakout")
        return
    if candidate.classification == "WEAK_CONSOLIDATION":
        active.consolidation = freeze(candidate)
        if active.machine.state == TREND_CONFIRMED:
            active.machine.move(CONSOLIDATION_FORMING, decision_time, "range_developing")
            active.forming_index = candidate.start_index


def _advance_breakout(
    active: _Active,
    fifteen: pd.DataFrame,
    index: int,
    trend: TrendReading,
    decision_time: pd.Timestamp,
    params: TrendConsolidationParams,
) -> None:
    consolidation = active.consolidation
    if consolidation is None or index <= consolidation.end_index:
        return
    candle = fifteen.iloc[index].to_dict()
    reading = evaluate_breakout(
        candle,
        consolidation,
        volume_baseline=_volume_baseline(fifteen, index, params.volume_lookback),
        trend_state=trend.state,
        bars_waited=index - consolidation.end_index,
        params=params,
    )
    active.breakout = reading
    if reading.confirmed:
        active.machine.move(BREAKOUT_CONFIRMED, decision_time, "breakout_confirmed")
        active.breakout_close = decision_time
        if params.require_retest:
            active.machine.move(RETEST_PENDING, decision_time, "watch_retest")
        return
    if reading.state == "BREAKOUT_FAILED":
        _terminal(active, decision_time, INVALIDATED, "breakout_failed")
    elif reading.state == "BREAKOUT_EXPIRED":
        _terminal(active, decision_time, EXPIRED, "breakout_expired")


def _waive_retest(active: _Active, decision_time: pd.Timestamp) -> None:
    active.machine.move(RETEST_PENDING, decision_time, "policy_waives_retest")
    active.machine.move(RETEST_CONFIRMED_STATE, decision_time, "policy_waives_retest")
    active.retest = None
    if active.consolidation is not None and active.retest_extreme is None:
        if active.machine.direction == "long":
            active.retest_extreme = active.consolidation.low
        else:
            active.retest_extreme = active.consolidation.high


def _note_retest_extreme(active: _Active, candle: Mapping[str, Any]) -> None:
    """Keep the most adverse price since the retest band was tagged.

    Args:
        active: Open setup. ``retest_extreme`` is updated in place.
        candle: Closed 5m bar that is part of the retest.
    """
    if active.machine.direction == "long":
        price = float(candle["low"])
        if active.retest_extreme is None or price < active.retest_extreme:
            active.retest_extreme = price
        return
    price = float(candle["high"])
    if active.retest_extreme is None or price > active.retest_extreme:
        active.retest_extreme = price


def _advance_retest(
    active: _Active,
    five: pd.DataFrame,
    index: int,
    trend: TrendReading,
    decision_time: pd.Timestamp,
    params: TrendConsolidationParams,
) -> None:
    if active.breakout_close is None or active.consolidation is None:
        return
    opened = pd.Timestamp(five["time"].iloc[index])
    if opened.tzinfo is None:
        opened = opened.tz_localize("UTC")
    if opened < active.breakout_close:
        return
    active.bars_since_breakout += 1
    candle = five.iloc[index].to_dict()
    reading = evaluate_retest(
        candle,
        active.consolidation,
        trend_state=trend.state,
        volume_baseline=_volume_baseline(five, index, params.volume_lookback),
        tagged=active.retest_tagged,
        params=params,
    )
    active.retest = reading
    if reading.in_band or active.retest_tagged:
        _note_retest_extreme(active, candle)
    if reading.in_band and not active.retest_tagged:
        active.retest_tagged = True
        active.bars_since_tag = 0
    elif active.retest_tagged:
        active.bars_since_tag += 1
    # 15m wait expressed in 5m bars. An untagged breakout must not stay open.
    untagged_limit = params.breakout_wait_bars * 3
    observation_elapsed = (
        active.retest_tagged and active.bars_since_tag > params.retest_observation_bars
    )
    no_tag_elapsed = not active.retest_tagged and active.bars_since_breakout > untagged_limit
    if observation_elapsed or no_tag_elapsed:
        _terminal(active, decision_time, EXPIRED, "retest_expired")
        return
    if reading.state == RETEST_CONFIRMED:
        active.machine.move(RETEST_CONFIRMED_STATE, decision_time, "retest_confirmed")
        return
    if reading.state == RETEST_FAILED:
        _terminal(active, decision_time, INVALIDATED, "retest_failed")


def _qualify(
    active: _Active,
    trend: TrendReading,
    five: pd.DataFrame,
    five_index: int,
    fifteen: pd.DataFrame,
    fifteen_index: int | None,
    decision_time: pd.Timestamp,
    h1: Mapping[str, Any],
    h4: Mapping[str, Any],
    params: TrendConsolidationParams,
    funding: pd.DataFrame | None,
    seen: set[str],
    records: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    symbol: str,
) -> None:
    consolidation = active.consolidation
    if consolidation is None or active.retest_extreme is None:
        _terminal(active, decision_time, INVALIDATED, "missing_bracket")
        records.append(_record(active, trend, None))
        return
    reference = float(five["close"].iloc[five_index])
    if not params.require_retest and active.breakout is not None:
        reference = float(active.breakout.boundary) + (
            active.breakout.distance_atr * consolidation.atr
            if active.machine.direction == "long"
            else -active.breakout.distance_atr * consolidation.atr
        )
    target = _structural_target(active.machine.direction, reference, h1, h4)
    geometry = propose_geometry(
        direction=active.machine.direction,
        entry=reference,
        retest_extreme=float(active.retest_extreme),
        atr=consolidation.atr,
        consolidation_high=consolidation.high,
        consolidation_low=consolidation.low,
        invalidation=consolidation.structural_invalidation,
        structural_target=target,
        params=params,
    )
    pattern_rows: dict[str, Any] = {}
    if fifteen_index is not None:
        pattern_rows["15m"] = fifteen.iloc[fifteen_index].to_dict()
    pattern_rows["5m"] = five.iloc[five_index].to_dict()
    scored = score_setup(
        trend,
        consolidation,
        active.breakout,
        active.retest,
        geometry,
        params=params,
        pattern_rows=pattern_rows,
        entry=reference,
    )
    signal = "HOLD"
    if scored.tradable:
        if scored.bucket == "HIGH_QUALITY":
            signal = "STRONG_BUY" if active.machine.direction == "long" else "STRONG_SELL"
        else:
            signal = "BUY" if active.machine.direction == "long" else "SELL"
    payload = {
        "signal": signal,
        "tradable": scored.tradable,
        "total_score": scored.total_score,
        "setup_score": scored.setup_score,
        "entry_score": scored.entry_score,
        "score_bucket": scored.bucket,
        "components": scored.components,
        "decision_time": decision_time,
        "setup_id": active.machine.setup_id,
        "state": ENTRY_QUALIFIED if scored.tradable else active.machine.state,
        "entry_price": reference,
        "stop_price": geometry.stop,
        "take_profit_price": geometry.target,
        "consolidation_high": consolidation.high,
        "consolidation_low": consolidation.low,
        "invalidation": list(scored.failed_gates) or ([geometry.reason] if geometry.reason else []),
        "score_maximum": 100.0,
        "score_stage": "entry",
    }
    payload = {
        key: value for key, value in payload.items() if key not in FORBIDDEN_FEATURE_COLUMNS
    }
    reason = "trend_consolidation_qualified" if scored.tradable else "trend_consolidation_rejected"
    decision = build_trend_consolidation_decision(
        symbol=symbol,
        scored=payload,
        reasons=[reason],
    )
    decisions.append(decision)
    if not scored.tradable or not claim_entry(active.machine.setup_id, seen):
        reason = "duplicate_setup" if scored.tradable else "gates_failed"
        _terminal(active, decision_time, INVALIDATED, reason)
        records.append(_record(active, trend, scored, geometry=geometry, decision=decision))
        return
    active.machine.move(ENTRY_QUALIFIED, decision_time, "entry_qualified")
    setup = {
        "setup_id": active.machine.setup_id,
        "signal_timestamp": pd.Timestamp(five["time"].iloc[five_index]).isoformat(),
        "bar_index": five_index,
        "direction": active.machine.direction,
        "timeframe": "5m",
        "stop_price": geometry.stop,
        "take_profit_price": geometry.target,
        "management": management_mode(params),
        "max_hold_bars": params.max_hold_5m_bars,
        "atr_14": consolidation.atr,
    }
    outcome = simulate_setup(setup, five, funding=funding)
    if outcome is None or not outcome.get("simulated"):
        _terminal(active, decision_time, INVALIDATED, "not_filled")
        records.append(
            _record(active, trend, scored, geometry=geometry, decision=decision, outcome=outcome)
        )
        return
    active.machine.move(TRADE_OPEN, decision_time, "trade_open")
    active.machine.move(TRADE_CLOSED, outcome["exit_timestamp"], str(outcome["exit_reason"]))
    records.append(
        _record(active, trend, scored, geometry=geometry, decision=decision, outcome=outcome)
    )


def _record(
    active: _Active,
    trend: TrendReading,
    scored: Any,
    *,
    geometry: Any = None,
    decision: dict[str, Any] | None = None,
    outcome: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    consolidation = active.consolidation
    row: dict[str, Any] = {
        "setup_id": active.machine.setup_id,
        "state": active.machine.state,
        "direction": active.machine.direction,
        "trend_state": trend.state,
        "trend_strength": trend.strength,
        "consolidation_start": None if consolidation is None else consolidation.start_timestamp,
        "consolidation_end": None if consolidation is None else consolidation.last_timestamp,
        "consolidation_high": None if consolidation is None else consolidation.high,
        "consolidation_low": None if consolidation is None else consolidation.low,
        "duration_bars": None if consolidation is None else consolidation.duration_bars,
        "range_atr": None if consolidation is None else consolidation.range_atr,
        "atr_contraction_ratio": None if consolidation is None else consolidation.atr_contraction_ratio,
        "bb_percentile": None if consolidation is None else consolidation.bb_percentile,
        "volume_ratio": None if consolidation is None else consolidation.volume_ratio,
        "volatility_regime": "low",
        "breakout_timestamp": None if active.breakout is None else active.breakout.timestamp,
        "retest_timestamp": None if active.retest is None else active.retest.timestamp,
        "setup_score": None if scored is None else scored.setup_score,
        "entry_score": None if scored is None else scored.entry_score,
        "total_score": None if scored is None else scored.total_score,
        "score_bucket": None if scored is None else scored.bucket,
        "invalidation": "" if scored is None else ",".join(scored.failed_gates),
        "reasons": ",".join(item.reason for item in active.machine.transitions),
        "simulated": False,
    }
    if consolidation is not None and consolidation.atr > 0.0:
        row["volatility_regime"] = "high" if consolidation.range_atr >= 2.0 else "low"
    if geometry is not None:
        row["stop_price"] = geometry.stop
        row["take_profit_price"] = geometry.target
    if outcome:
        row.update(dict(outcome))
    if decision is not None:
        row["decision_path"] = decision.get("decision_path")
        row["execution_authorized"] = False
    return row


def performance_report(trades: pd.DataFrame) -> dict[str, Any]:
    """Summarize simulated trades and the equity curve separately.

    Args:
        trades: Replay rows. Only rows with ``simulated`` true are counted.

    Returns:
        Trade-level metrics and equity-curve metrics. An empty frame is a
        zero result, not a profit.
    """
    if trades is None or trades.empty or "simulated" not in trades.columns:
        taken = pd.DataFrame()
    else:
        taken = trades.loc[trades["simulated"] == True].copy()  # noqa: E712
    if taken.empty:
        return {
            "trades": 0,
            "win_rate": 0.0,
            "profit_factor": 0.0,
            "net_return": 0.0,
            "average_r": 0.0,
            "expectancy": 0.0,
            "max_consecutive_losses": 0,
            "average_holding_seconds": 0.0,
            "long_expectancy": 0.0,
            "short_expectancy": 0.0,
            "by_volatility_regime": {},
            "by_trend_strength": {},
            "by_consolidation_duration": {},
            "by_score_bucket": {},
            "fees_and_funding_pct_of_gross_profit": None,
            "equity": {
                "net_return": 0.0,
                "max_drawdown": 0.0,
                "sharpe": 0.0,
                "sortino": 0.0,
            },
        }
    nets = taken["net_return"].astype(float)
    wins = nets[nets > 0.0]
    losses = nets[nets < 0.0]
    profit_factor = float(wins.sum() / abs(losses.sum())) if len(losses) and len(wins) else 0.0
    if len(losses) == 0 and len(wins):
        profit_factor = float("inf")
    risk = (taken["entry_price"] - taken["stop_price"]).abs() / taken["entry_price"].replace(0.0, np.nan)
    r_multiple = (nets / risk.replace(0.0, np.nan)).replace([np.inf, -np.inf], np.nan)
    streak = 0
    worst = 0
    for label in taken.get("outcome_label", pd.Series(dtype=str)).tolist():
        if label == "loss":
            streak += 1
            worst = max(worst, streak)
        else:
            streak = 0
    gross = taken["gross_return"].astype(float) if "gross_return" in taken.columns else nets
    gross_profit = float(gross[gross > 0.0].sum())
    fees = float(taken["fee_return"].astype(float).sum()) if "fee_return" in taken.columns else 0.0
    funding = float(taken["funding_pnl"].astype(float).sum()) if "funding_pnl" in taken.columns else 0.0
    cost_pct = None if gross_profit <= 0.0 else float((fees + abs(funding)) / gross_profit * 100.0)
    equity = (1.0 + nets).cumprod()
    peak = equity.cummax()
    drawdown = float((peak - equity).max()) if len(equity) else 0.0
    deviation = float(nets.std(ddof=0))
    sharpe = 0.0 if deviation == 0.0 else float(nets.mean() / deviation * np.sqrt(len(nets)))
    downside = nets.where(nets < 0.0, 0.0)
    down_dev = float(downside.std(ddof=0))
    sortino = 0.0 if down_dev == 0.0 else float(nets.mean() / down_dev * np.sqrt(len(nets)))

    def _group(column: str) -> dict[str, float]:
        if column not in taken.columns:
            return {}
        grouped = taken.groupby(taken[column].astype(str))["net_return"].mean()
        return {str(key): float(value) for key, value in grouped.items()}

    strength = pd.cut(
        taken["trend_strength"].astype(float),
        bins=[-0.01, 0.5, 0.8, 1.01],
        labels=["weak", "moderate", "strong"],
    )
    return {
        "trades": int(len(taken)),
        "win_rate": float((nets > 0.0).mean()),
        "profit_factor": profit_factor,
        "net_return": float(nets.sum()),
        "average_r": float(r_multiple.mean()) if r_multiple.notna().any() else 0.0,
        "expectancy": float(nets.mean()),
        "max_consecutive_losses": int(worst),
        "average_holding_seconds": float(taken["holding_seconds"].astype(float).mean())
        if "holding_seconds" in taken.columns
        else 0.0,
        "long_expectancy": float(taken.loc[taken["direction"] == "long", "net_return"].mean())
        if (taken["direction"] == "long").any()
        else 0.0,
        "short_expectancy": float(taken.loc[taken["direction"] == "short", "net_return"].mean())
        if (taken["direction"] == "short").any()
        else 0.0,
        "by_volatility_regime": _group("volatility_regime"),
        "by_trend_strength": {
            str(key): float(value)
            for key, value in (
                taken.assign(_strength=strength)
                .groupby("_strength", observed=False)["net_return"]
                .mean()
                .items()
            )
            if pd.notna(value)
        },
        "by_consolidation_duration": _group("duration_bars"),
        "by_score_bucket": _group("score_bucket"),
        "fees_and_funding_pct_of_gross_profit": cost_pct,
        "equity": {
            "net_return": float(equity.iloc[-1] - 1.0),
            "max_drawdown": drawdown,
            "sharpe": sharpe,
            "sortino": sortino,
        },
    }


def partition_trades(
    trades: pd.DataFrame,
    bar_count: int,
    embargo: int,
) -> dict[str, pd.DataFrame]:
    """Split simulated setups into train, validation, embargo, and sealed.

    Args:
        trades: Replay rows with ``bar_index``.
        bar_count: Number of 5m bars in the replay clock.
        embargo: Bars dropped before each later split. Use at least the
            maximum setup window plus the maximum hold.

    Returns:
        Frames for ``train``, ``validation``, ``embargo``, and ``sealed``.
        The sealed rows are not a license to change parameters.
    """
    empty = {name: trades.iloc[0:0] for name in ("train", "validation", "embargo", "sealed")}
    if trades is None or trades.empty or bar_count < 3 or "bar_index" not in trades.columns:
        return empty
    train_end, validation_end, _sealed = chronological_bounds(bar_count)
    labels = []
    for raw in trades["bar_index"].tolist():
        if raw is None or (isinstance(raw, float) and np.isnan(raw)):
            labels.append("embargo")
            continue
        index = int(raw)
        if index < train_end - embargo:
            labels.append("train")
        elif train_end <= index < validation_end - embargo:
            labels.append("validation")
        elif index >= validation_end:
            labels.append("sealed")
        else:
            labels.append("embargo")
    tagged = trades.copy()
    tagged["_split"] = labels
    return {name: tagged.loc[tagged["_split"] == name].drop(columns=["_split"]) for name in empty}


def embargo_bars(params: TrendConsolidationParams | None = None) -> int:
    """Return an embargo that covers the setup window and the hold.

    Args:
        params: Thresholds. The registry default is used when omitted.

    Returns:
        5m bar count.
    """
    resolved = params if params is not None else resolve_params()
    window = resolved.max_consolidation_bars * (BAR_MINUTES["15m"] // BAR_MINUTES["5m"])
    return int(window + resolved.retest_observation_bars + resolved.max_hold_5m_bars)


def sealed_report(
    trades: pd.DataFrame,
    bar_count: int,
    params: TrendConsolidationParams | None = None,
) -> dict[str, Any]:
    """Score only the sealed tail.

    Args:
        trades: Replay rows.
        bar_count: 5m clock length.
        params: Used for the embargo length. This function does not retune.

    Returns:
        Performance of the sealed rows.
    """
    parts = partition_trades(trades, bar_count, embargo_bars(params))
    report = performance_report(parts["sealed"])
    report["sealed_only"] = True
    return report


def run_ablation(
    frames: Mapping[str, pd.DataFrame],
    params: TrendConsolidationParams | None = None,
    *,
    funding: pd.DataFrame | None = None,
) -> dict[str, dict[str, Any]]:
    """Rerun the replay with one gate disabled at a time.

    Args:
        frames: Synchronized OHLCV.
        params: Full-strategy thresholds.
        funding: Optional funding candles.

    Returns:
        Metrics for the full run and for each disabled gate.
    """
    resolved = params if params is not None else resolve_params()
    report = {"full": performance_report(run_replay(frames, resolved, funding=funding).trades)}
    for name in _ABLATIONS:
        varied = replace(resolved, **{name: False})
        report[name] = performance_report(run_replay(frames, varied, funding=funding).trades)
    return report


def baseline_mtf(
    frames: Mapping[str, pd.DataFrame],
    *,
    funding: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Simulate the existing multi-timeframe scorer without changing it.

    Args:
        frames: OHLCV for the four swinging resolutions.
        funding: Optional funding candles.

    Returns:
        Portfolio simulation of the scorer's directional signals. Brackets
        stay on the scorer's ATR defaults.
    """
    analysis = {name: prepare_frame(frames[name]) for name in RESOLUTIONS}
    five = normalize_ohlcv(frames["5m"])
    setups: list[dict[str, Any]] = []
    for index in range(len(five)):
        opened = pd.Timestamp(five["time"].iloc[index])
        if opened.tzinfo is None:
            opened = opened.tz_localize("UTC")
        decision_time = opened + pd.Timedelta(minutes=BAR_MINUTES["5m"])
        scored = score_frames(
            frames,
            as_of=decision_time,
            prepared=analysis,
            include_engine_a=False,
        )
        signal = str(scored.get("signal") or "HOLD")
        if signal not in ("BUY", "SELL", "STRONG_BUY", "STRONG_SELL"):
            continue
        setups.append(
            {
                "setup_id": f"mtf-{index}",
                "signal_timestamp": opened.isoformat(),
                "bar_index": int(
                    scored.get("bar_index") if scored.get("bar_index") is not None else index
                ),
                "direction": "long" if "BUY" in signal else "short",
                "timeframe": "5m",
                "atr_14": scored.get("atr"),
            }
        )
    if not setups:
        return pd.DataFrame()
    return simulate_portfolio(pd.DataFrame(setups), five, funding=funding)


def run_baselines(
    frames: Mapping[str, pd.DataFrame],
    params: TrendConsolidationParams | None = None,
    *,
    funding: pd.DataFrame | None = None,
    include_mtf: bool = True,
) -> dict[str, dict[str, Any]]:
    """Compare the scorer and the breakout variants under the same costs.

    Args:
        frames: Synchronized OHLCV.
        params: Thresholds copied into each policy.
        funding: Optional funding candles.
        include_mtf: When true, also replay ``score_frames`` unchanged.

    Returns:
        Performance for each baseline. The full policy is the proposed
        strategy.
    """
    resolved = params if params is not None else resolve_params()
    report: dict[str, dict[str, Any]] = {}
    if include_mtf:
        report["mtf_scorer"] = performance_report(baseline_mtf(frames, funding=funding))
    for policy in ENTRY_POLICIES:
        varied = params_for_policy(policy, resolved)
        report[policy] = performance_report(run_replay(frames, varied, funding=funding).trades)
    return report
