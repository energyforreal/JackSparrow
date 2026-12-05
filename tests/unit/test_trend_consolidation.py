"""Gates, symmetry, causality, and the unauthorized TC-BR decision."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from research.swinging.contract import FORBIDDEN_FEATURE_COLUMNS, SLIPPAGE_BPS, TAKER_FEE_RATE
from research.swinging.consolidation_detector import freeze, measure_window
from research.swinging.mtf_score import _closed_row
from research.swinging.outcomes import simulate_setup
from research.swinging.quality import closed_bar_position
from research.swinging.trend_consolidation_backtest import (
    claim_entry,
    performance_report,
    run_baselines,
    run_replay,
)
from research.swinging.trend_consolidation_params import resolve_params
from research.swinging.trend_consolidation_live import _watch_scored
from research.swinging.trend_consolidation_score import (
    ENTRY_POINTS,
    SETUP_POINTS,
    WATCH_MAXIMUM,
    classify_score,
    propose_geometry,
    score_setup,
)
from research.swinging.trend_consolidation_state import (
    CONSOLIDATION_CONFIRMED,
    ENTRY_QUALIFIED,
    SetupMachine,
    TransitionError,
)
from research.swinging.trend_consolidation_live import evaluate_trend_consolidation
from types import SimpleNamespace

from research.swinging.trend_detector import (
    TREND_DOWN,
    TREND_INVALIDATED,
    TREND_UP,
    TrendReading,
    detect_trend,
    explain_trend,
    format_trend_diag,
    trend_persists,
)
from tests.unit.swinging_fixtures import make_ohlcv

_SLIP = SLIPPAGE_BPS / 10_000.0
_START = "2024-01-01"


def _trend_row(*, bullish: bool) -> dict[str, float]:
    if bullish:
        return {
            "close": 120.0,
            "ema_20": 110.0,
            "ema_50": 100.0,
            "ema_200": 90.0,
            "ema_20_slope": 0.4,
            "adx_14": 30.0,
            "plus_di": 28.0,
            "minus_di": 12.0,
        }
    reflected = _trend_row(bullish=True)
    anchor = 1000.0
    reflected["close"] = anchor - reflected["close"]
    reflected["ema_20"] = anchor - 110.0
    reflected["ema_50"] = anchor - 100.0
    reflected["ema_200"] = anchor - 90.0
    reflected["ema_20_slope"] = -0.4
    reflected["plus_di"] = 12.0
    reflected["minus_di"] = 28.0
    return reflected


def _structure_row(*, bullish: bool, choch: float = 0.0, choch_age: float = 40.0) -> dict[str, float]:
    sign = 1.0 if bullish else -1.0
    return {
        "structure_bias": sign,
        "last_bos_side": sign,
        "last_choch_side": choch,
        "bars_since_bos": 2.0,
        "bars_since_choch": choch_age,
        "support_price": 108.0 if bullish else 888.0,
        "resistance_price": 112.0 if bullish else 892.0,
    }


def _indicator_frame(frame: pd.DataFrame, *, bullish: bool) -> pd.DataFrame:
    work = frame.copy()
    sign = 1.0 if bullish else -1.0
    work["ema_20"] = 110.0 if bullish else 890.0
    work["ema_50"] = 100.0 if bullish else 900.0
    work["ema_200"] = 90.0 if bullish else 910.0
    work["ema_20_slope"] = 0.4 * sign
    work["adx_14"] = 30.0
    work["plus_di"] = 28.0 if bullish else 12.0
    work["minus_di"] = 12.0 if bullish else 28.0
    work["atr_14"] = 1.0
    work["structure_bias"] = sign
    work["last_bos_side"] = sign
    work["last_choch_side"] = 0.0
    work["bars_since_bos"] = 2.0
    work["bars_since_choch"] = 40.0
    work["support_price"] = 108.0 if bullish else 888.0
    work["resistance_price"] = 112.0 if bullish else 892.0
    return work


def _fifteen_minute(*, tight_bars: int = 6, breakout: bool = True) -> pd.DataFrame:
    count = 40
    times = pd.date_range(_START, periods=count, freq="15min", tz="UTC")
    close = np.array([89.0 + index for index in range(count)], dtype=float)
    opened = close - 0.05
    high = close + 0.6
    low = close - 0.6
    volume = np.full(count, 20.0)
    atr = np.full(count, 1.0)
    bandwidth = np.full(count, 1.0)
    start = 20
    end = start + tight_bars
    close[start:end] = 108.2
    opened[start:end] = 108.1
    high[start:end] = 108.4
    low[start:end] = 108.0
    volume[start:end] = 10.0
    atr[start:] = 0.5
    bandwidth[start:end] = 0.2
    if breakout and end < count:
        opened[end] = 108.42
        high[end] = 108.58
        low[end] = 108.40
        close[end] = 108.55
        volume[end] = 80.0
    return pd.DataFrame(
        {
            "time": times,
            "open": opened,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "atr_14": atr,
            "bb_width": bandwidth,
        }
    )


def _five_minute() -> pd.DataFrame:
    count = 120
    times = pd.date_range(_START, periods=count, freq="5min", tz="UTC")
    close = np.full(count, 108.3)
    opened = close - 0.02
    high = close + 0.05
    low = close - 0.05
    volume = np.full(count, 10.0)
    retest = int((pd.Timestamp("2024-01-01 06:45", tz="UTC") - times[0]) / pd.Timedelta(minutes=5))
    opened[retest] = 108.38
    high[retest] = 108.55
    low[retest] = 108.35
    close[retest] = 108.50
    volume[retest] = 20.0
    opened[retest + 1] = 108.52
    close[retest + 1 :] = 108.6
    opened[retest + 2 :] = 108.58
    high[retest + 1 :] = 108.7
    low[retest + 1 :] = 108.45
    return pd.DataFrame(
        {
            "time": times,
            "open": opened,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


def _frames(*, tight_bars: int = 6, breakout: bool = True, bullish: bool = True) -> dict[str, pd.DataFrame]:
    higher = _indicator_frame(make_ohlcv(8, freq="1h", price=110.0), bullish=True)
    trend = _indicator_frame(make_ohlcv(3, freq="4h", price=120.0), bullish=True)
    fifteen = _fifteen_minute(tight_bars=tight_bars, breakout=breakout)
    five = _five_minute()
    frames = {"5m": five, "15m": fifteen, "1h": higher, "4h": trend}
    if bullish:
        return frames
    return {name: _reflect_frame(frame) for name, frame in frames.items()}


def _reflect_frame(frame: pd.DataFrame, anchor: float = 1000.0) -> pd.DataFrame:
    out = frame.copy()
    out["open"] = anchor - frame["open"]
    out["close"] = anchor - frame["close"]
    out["high"] = anchor - frame["low"]
    out["low"] = anchor - frame["high"]
    for column in ("ema_20", "ema_50", "ema_200"):
        if column in out.columns:
            out[column] = anchor - frame[column]
    if "ema_20_slope" in out.columns:
        out["ema_20_slope"] = -frame["ema_20_slope"]
    if "plus_di" in out.columns and "minus_di" in out.columns:
        out["plus_di"] = frame["minus_di"]
        out["minus_di"] = frame["plus_di"]
    for column in ("structure_bias", "last_bos_side", "last_choch_side"):
        if column in out.columns:
            out[column] = -frame[column]
    if "support_price" in out.columns and "resistance_price" in out.columns:
        out["support_price"] = anchor - frame["resistance_price"]
        out["resistance_price"] = anchor - frame["support_price"]
    return out


def _params(**overrides: object):
    values = {"max_hold_5m_bars": 4}
    values.update(overrides)
    return resolve_params(values)


def _simulated(result) -> pd.DataFrame:
    if result.trades.empty or "simulated" not in result.trades.columns:
        return result.trades.iloc[0:0]
    return result.trades.loc[result.trades["simulated"] == True]  # noqa: E712


def test_closed_bar_clock_matches_the_mtf_scorer() -> None:
    frame = make_ohlcv(8, freq="15min")
    decision = pd.Timestamp(frame["time"].iloc[3]) + pd.Timedelta(minutes=16)
    position = closed_bar_position(frame, "15m", decision)
    row = _closed_row(frame, "15m", decision)
    assert position == 3
    assert row is not None
    assert int(row.name) == position


def test_no_trade_without_an_established_trend() -> None:
    frames = _frames()
    frames["4h"]["adx_14"] = 10.0
    result = run_replay(frames, _params())
    assert _simulated(result).empty


def test_explain_trend_names_a_complete_setup() -> None:
    diag = explain_trend(_trend_row(bullish=True), _structure_row(bullish=True), _params())
    assert diag["trend_state"] == TREND_UP
    assert diag["aligned"] is True
    assert diag["h4_misses"] == []
    assert diag["h1_misses"] == []
    assert diag["h4_flags"]["adx"] is True
    assert len(format_trend_diag(diag)) <= 117


def test_explain_trend_names_the_failed_adx_flag() -> None:
    h4 = _trend_row(bullish=True)
    h4["adx_14"] = 10.0
    diag = explain_trend(h4, _structure_row(bullish=True), _params())
    assert diag["trend_state"] == "NOT_TRENDING"
    assert diag["aligned"] is False
    assert diag["h4_misses"] == ["adx"]
    assert diag["strength"] == 0.8
    assert diag["h1_misses"] == ["no_4h_trend"]
    assert diag["h1_misses_if_4h"] == []


def test_explain_trend_names_a_stale_break_of_structure() -> None:
    h1 = _structure_row(bullish=True)
    h1["bars_since_bos"] = 20.0
    diag = explain_trend(_trend_row(bullish=True), h1, _params())
    assert diag["h4_misses"] == []
    assert diag["h1_misses"] == ["bos_age"]
    assert diag["aligned"] is False
    reading = detect_trend(_trend_row(bullish=True), h1, _params())
    assert reading.aligned is False


def test_opposing_choch_blocks_the_setup() -> None:
    frames = _frames()
    frames["1h"]["last_choch_side"] = -1.0
    frames["1h"]["bars_since_choch"] = 1.0
    frames["1h"]["bars_since_bos"] = 5.0
    result = run_replay(frames, _params())
    assert _simulated(result).empty
    reading = detect_trend(frames["4h"].iloc[0].to_dict(), frames["1h"].iloc[0].to_dict(), _params())
    assert reading.state == "TREND_INVALIDATED"


def test_no_trade_inside_an_unconfirmed_consolidation() -> None:
    result = run_replay(_frames(tight_bars=3), _params())
    assert _simulated(result).empty


def test_no_trade_without_a_confirmed_breakout() -> None:
    result = run_replay(_frames(breakout=False), _params(breakout_wait_bars=2))
    assert _simulated(result).empty
    assert result.trades["reasons"].str.contains("breakout_expired").any()


def test_failed_retest_does_not_enter() -> None:
    frames = _frames()
    retest = int(
        (pd.Timestamp("2024-01-01 06:45", tz="UTC") - frames["5m"]["time"].iloc[0])
        / pd.Timedelta(minutes=5)
    )
    frames["5m"].loc[retest, "open"] = 108.5
    frames["5m"].loc[retest, "high"] = 108.55
    frames["5m"].loc[retest, "low"] = 100.0
    frames["5m"].loc[retest, "close"] = 101.0
    result = run_replay(frames, _params())
    assert _simulated(result).empty
    assert result.trades["reasons"].str.contains("retest_failed").any()


def test_forming_candle_is_not_an_entry() -> None:
    frames = _frames()
    result = run_replay(frames, _params(), as_of=pd.Timestamp("2024-01-01 06:47", tz="UTC"))
    assert _simulated(result).empty


def test_shallow_retest_hold_qualifies() -> None:
    frames = _frames()
    retest = int(
        (pd.Timestamp("2024-01-01 06:45", tz="UTC") - frames["5m"]["time"].iloc[0])
        / pd.Timedelta(minutes=5)
    )
    frames["5m"].loc[retest, "open"] = 108.46
    frames["5m"].loc[retest, "high"] = 108.60
    frames["5m"].loc[retest, "low"] = 108.45
    frames["5m"].loc[retest, "close"] = 108.58
    frames["5m"].loc[retest, "volume"] = 20.0
    result = run_replay(frames, _params())
    assert len(_simulated(result)) == 1


def test_wick_past_the_chase_distance_still_holds() -> None:
    frames = _frames()
    retest = int(
        (pd.Timestamp("2024-01-01 06:45", tz="UTC") - frames["5m"]["time"].iloc[0])
        / pd.Timedelta(minutes=5)
    )
    frames["5m"].loc[retest, "high"] = 130.0
    follow = retest + 1
    frames["5m"].loc[follow, "open"] = 108.42
    frames["5m"].loc[follow, "high"] = 108.60
    frames["5m"].loc[follow, "low"] = 108.41
    frames["5m"].loc[follow, "close"] = 108.56
    frames["5m"].loc[follow, "volume"] = 20.0
    result = run_replay(frames, _params())
    assert len(_simulated(result)) == 1
    assert not result.trades["reasons"].str.contains("retest_expired").any()


def test_later_bar_confirms_a_tag_that_closed_inside() -> None:
    frames = _frames()
    retest = int(
        (pd.Timestamp("2024-01-01 06:45", tz="UTC") - frames["5m"]["time"].iloc[0])
        / pd.Timedelta(minutes=5)
    )
    frames["5m"].loc[retest, "open"] = 108.50
    frames["5m"].loc[retest, "high"] = 108.55
    frames["5m"].loc[retest, "low"] = 108.30
    frames["5m"].loc[retest, "close"] = 108.32
    frames["5m"].loc[retest, "volume"] = 20.0
    follow = retest + 1
    frames["5m"].loc[follow, "open"] = 108.42
    frames["5m"].loc[follow, "high"] = 108.60
    frames["5m"].loc[follow, "low"] = 108.41
    frames["5m"].loc[follow, "close"] = 108.56
    frames["5m"].loc[follow, "volume"] = 20.0
    result = run_replay(frames, _params())
    assert len(_simulated(result)) == 1


def test_expired_retest_does_not_enter() -> None:
    frames = _frames()
    retest = int(
        (pd.Timestamp("2024-01-01 06:45", tz="UTC") - frames["5m"]["time"].iloc[0])
        / pd.Timedelta(minutes=5)
    )
    frames["5m"].loc[retest, "low"] = 108.7
    frames["5m"].loc[retest, "close"] = 108.8
    result = run_replay(frames, _params(retest_observation_bars=1, max_chase_atr=0.2))
    assert _simulated(result).empty


def test_qualified_long_enters_on_the_next_open_and_pays_costs() -> None:
    funding = pd.DataFrame(
        {
            "time": [pd.Timestamp("2024-01-01 07:00", tz="UTC")],
            "funding_rate": [0.0001],
        }
    )
    result = run_replay(_frames(), _params(), funding=funding)
    taken = _simulated(result)
    assert len(taken) == 1
    trade = taken.iloc[0]
    assert trade["direction"] == "long"
    assert trade["consolidation_high"] == pytest.approx(108.4)
    assert trade["entry_price"] == pytest.approx(108.52 * (1.0 + _SLIP))
    assert trade["entry_price"] != pytest.approx(108.50)
    assert trade["fee_return"] == pytest.approx(2.0 * TAKER_FEE_RATE)
    assert trade["slippage_return"] > 0.0
    assert trade["missing_funding"] == False  # noqa: E712
    assert trade["execution_authorized"] == False  # noqa: E712
    assert result.decisions[0]["risk"]["position_size"] == 0.0
    assert result.decisions[0]["execution_authorized"] is False
    assert result.decisions[0]["decision_path"] == "trend_consolidation"
    assert FORBIDDEN_FEATURE_COLUMNS.isdisjoint(result.decisions[0])


def test_boundaries_stay_frozen_after_the_breakout() -> None:
    result = run_replay(_frames(), _params())
    trade = _simulated(result).iloc[0]
    assert trade["consolidation_high"] == pytest.approx(108.4)
    assert trade["consolidation_high"] < 108.58


def test_reflected_series_takes_the_short_side() -> None:
    bullish = detect_trend(_trend_row(bullish=True), _structure_row(bullish=True), _params())
    bearish = detect_trend(_trend_row(bullish=False), _structure_row(bullish=False), _params())
    assert bullish.state == TREND_UP
    assert bearish.state == TREND_DOWN
    result = run_replay(_frames(bullish=False), _params())
    taken = _simulated(result)
    assert len(taken) == 1
    assert taken.iloc[0]["direction"] == "short"


def test_duplicate_setup_id_cannot_enter_twice() -> None:
    seen: set[str] = set()
    assert claim_entry("tcbr-long-1", seen) is True
    assert claim_entry("tcbr-long-1", seen) is False
    result = run_replay(_frames(), _params())
    assert len(_simulated(result)) == 1


def test_high_score_with_a_failed_retest_is_rejected() -> None:
    decision = classify_score(
        setup_score=70,
        entry_score=25,
        gates={"retest": False, "trend": True},
    )
    assert decision.total_score == 95
    assert decision.tradable is False
    assert decision.bucket == "REJECT"


def test_complete_gates_below_75_stay_unqualified() -> None:
    decision = classify_score(
        setup_score=50,
        entry_score=20,
        gates={"trend": True, "retest": True, "breakout": True},
    )
    assert decision.total_score == 70
    assert decision.bucket == "WATCH"
    assert decision.tradable is False


def test_wide_stop_and_poor_reward_are_rejected() -> None:
    wide = propose_geometry(
        direction="long",
        entry=108.5,
        retest_extreme=100.0,
        atr=0.5,
        consolidation_high=108.4,
        consolidation_low=108.0,
        invalidation=None,
        structural_target=120.0,
        params=_params(),
    )
    assert wide.accepted is False
    assert wide.reason == "stop_too_wide"
    assert wide.stop_valid is True
    assert wide.stop_within_max_risk is False
    assert wide.risk_reward_valid is False
    poor = propose_geometry(
        direction="long",
        entry=108.5,
        retest_extreme=108.35,
        atr=0.5,
        consolidation_high=108.4,
        consolidation_low=108.0,
        invalidation=None,
        structural_target=108.7,
        params=_params(),
    )
    assert poor.accepted is False
    assert poor.reason == "risk_reward"
    assert poor.stop_within_max_risk is True
    assert poor.target_valid is True
    assert poor.risk_reward_valid is False


def test_far_trend_support_does_not_widen_the_stop() -> None:
    bracket = propose_geometry(
        direction="long",
        entry=108.5,
        retest_extreme=108.35,
        atr=0.5,
        consolidation_high=108.4,
        consolidation_low=108.0,
        invalidation=100.0,
        structural_target=110.0,
        params=_params(),
    )
    assert bracket.stop == pytest.approx(108.25)
    assert bracket.stop != pytest.approx(99.9)
    assert bracket.stop_valid is True
    assert bracket.stop_within_max_risk is True
    assert bracket.accepted is True


def test_state_machine_cannot_skip_to_entry() -> None:
    machine = SetupMachine(setup_id="tcbr-test", state=CONSOLIDATION_CONFIRMED)
    with pytest.raises(TransitionError):
        machine.move(ENTRY_QUALIFIED, "2024-01-01T00:00:00Z", "skip")


def test_explicit_brackets_replace_the_atr_default() -> None:
    bars = make_ohlcv(8, drift=0.0)
    bars.loc[1, "open"] = 100.0
    bars.loc[1, "high"] = 101.0
    bars.loc[1, "low"] = 99.0
    outcome = simulate_setup(
        {
            "setup_id": "explicit",
            "signal_timestamp": pd.Timestamp(bars["time"].iloc[0]).isoformat(),
            "bar_index": 0,
            "direction": "long",
            "timeframe": "5m",
            "atr_14": 10.0,
            "stop_price": 90.0,
            "take_profit_price": 130.0,
            "max_hold_bars": 2,
        },
        bars,
    )
    assert outcome is not None
    assert outcome["stop_price"] == 90.0
    assert outcome["take_profit_price"] == 130.0
    assert outcome["entry_price"] == pytest.approx(100.0 * (1.0 + _SLIP))
    assert outcome["fee_return"] == pytest.approx(2.0 * TAKER_FEE_RATE)


def test_management_variations_cannot_be_combined() -> None:
    with pytest.raises(ValueError):
        resolve_params({"move_stop_to_breakeven": True, "trail_stop": True})


def test_frozen_window_ignores_a_later_high() -> None:
    frame = _fifteen_minute()
    measured = measure_window(frame, 20, 25, "long", support=108.0, params=_params())
    locked = freeze(measured)
    frame.loc[26, "high"] = 130.0
    assert locked.high == pytest.approx(108.4)
    assert locked.frozen is True


def _band_frame(low: float, high: float) -> pd.DataFrame:
    count = 30
    close = np.full(count, (low + high) / 2.0)
    return pd.DataFrame(
        {
            "time": pd.date_range(_START, periods=count, freq="15min", tz="UTC"),
            "open": close,
            "high": np.full(count, high),
            "low": np.full(count, low),
            "close": close,
            "volume": np.full(count, 10.0),
            "atr_14": np.full(count, 1.0),
            "bb_width": np.full(count, 0.2),
        }
    )


def _band_params():
    return _params(require_atr_contraction=False, require_bollinger=False)


def test_long_range_inside_the_support_band_is_kept() -> None:
    held = measure_window(
        _band_frame(99.2, 100.4),
        20,
        25,
        "long",
        support=100.0,
        level_atr=2.0,
        params=_band_params(),
    )
    broken = measure_window(
        _band_frame(98.5, 100.4),
        20,
        25,
        "long",
        support=100.0,
        level_atr=2.0,
        params=_band_params(),
    )
    assert held.classification == "VALID_BULLISH_CONSOLIDATION"
    assert broken.classification == "INVALID_CONSOLIDATION"


def test_short_range_inside_the_resistance_band_is_kept() -> None:
    held = measure_window(
        _band_frame(99.6, 100.8),
        20,
        25,
        "short",
        resistance=100.0,
        level_atr=2.0,
        params=_band_params(),
    )
    broken = measure_window(
        _band_frame(99.6, 101.5),
        20,
        25,
        "short",
        resistance=100.0,
        level_atr=2.0,
        params=_band_params(),
    )
    assert held.classification == "VALID_BEARISH_CONSOLIDATION"
    assert broken.classification == "INVALID_CONSOLIDATION"


def test_range_that_trades_through_the_midpoint_still_enters() -> None:
    frames = _frames()
    frames["15m"].loc[20:25, "low"] = 107.6
    result = run_replay(frames, _params())
    assert len(_simulated(result)) == 1
    assert _simulated(result).iloc[0]["direction"] == "long"


def test_reflected_band_penetration_still_enters_short() -> None:
    frames = _frames()
    frames["15m"].loc[20:25, "low"] = 107.6
    reflected = {name: _reflect_frame(frame) for name, frame in frames.items()}
    result = run_replay(reflected, _params())
    taken = _simulated(result)
    assert len(taken) == 1
    assert taken.iloc[0]["direction"] == "short"


def test_close_beyond_the_zone_edge_invalidates_the_setup() -> None:
    frames = _frames()
    frames["15m"].loc[22, ["low", "close"]] = [106.4, 106.5]
    result = run_replay(frames, _params())
    assert _simulated(result).empty
    assert result.trades["reasons"].str.contains("structural_break").any()


def test_adx_drop_during_consolidation_does_not_invalidate() -> None:
    frames = _frames()
    frames["4h"].loc[1, "time"] = pd.Timestamp("2024-01-01 02:00", tz="UTC")
    frames["4h"].loc[1, "adx_14"] = 10.0
    established = detect_trend(
        frames["4h"].iloc[0].to_dict(),
        frames["1h"].iloc[0].to_dict(),
        _params(),
    )
    paused = frames["4h"].iloc[1].to_dict()
    held = trend_persists(established, paused, frames["1h"].iloc[0].to_dict(), _params())
    assert established.state == TREND_UP
    assert held.state == TREND_UP
    assert held.persistence == "intact"
    assert held.strength == pytest.approx(0.8)
    result = run_replay(frames, _params())
    assert len(_simulated(result)) == 1
    assert not result.trades["reasons"].str.contains("not_trending").any()


def test_opposing_choch_during_a_setup_invalidates_it() -> None:
    frames = _frames()
    frames["1h"].loc[5, "last_choch_side"] = -1.0
    frames["1h"].loc[5, "bars_since_choch"] = 1.0
    frames["1h"].loc[5, "bars_since_bos"] = 5.0
    result = run_replay(frames, _params())
    assert _simulated(result).empty
    assert result.trades["reasons"].str.contains("opposing_choch").any()


def test_ema_reversal_ends_persistence() -> None:
    established = detect_trend(_trend_row(bullish=True), _structure_row(bullish=True), _params())
    reversed_trend = _trend_row(bullish=False)
    held = trend_persists(established, reversed_trend, _structure_row(bullish=True), _params())
    assert held.state == TREND_INVALIDATED
    assert held.persistence == "ema_reversed"


def test_weak_consolidation_remains_on_the_watch_score() -> None:
    frames = _frames(breakout=False)
    # Keep the bar range as wide as the climb so the window stays weak
    # after indicators are rebuilt from OHLC.
    frames["15m"].loc[20:25, "high"] = 108.8
    frames["15m"].loc[20:25, "low"] = 107.6
    frames["15m"].loc[20:25, "open"] = 108.1
    frames["15m"].loc[20:25, "close"] = 108.2
    live = evaluate_trend_consolidation(
        frames,
        as_of=pd.Timestamp("2024-01-01 06:00", tz="UTC"),
    )
    decision = live.trading_decision
    assert decision["state"] == "CONSOLIDATION_FORMING"
    assert decision["consolidation_status"] == "consolidation_weak"
    assert decision["consolidation_high"] == pytest.approx(108.8)
    assert decision["consolidation_low"] == pytest.approx(107.6)
    assert decision["score_breakdown"]["consolidation_15m"] > 0.0
    assert decision["signal"] == "HOLD"


def test_retest_without_confirmation_candle_does_not_enter() -> None:
    frames = _frames()
    retest = int(
        (pd.Timestamp("2024-01-01 06:45", tz="UTC") - frames["5m"]["time"].iloc[0])
        / pd.Timedelta(minutes=5)
    )
    frames["5m"].loc[retest, "volume"] = 0.01
    result = run_replay(frames, _params())
    assert _simulated(result).empty


def test_awarded_points_fit_inside_the_blocks() -> None:
    trend = SimpleNamespace(
        state="TREND_UP",
        direction="long",
        strength=1.0,
        aligned=True,
        invalidated=False,
    )
    consolidation = SimpleNamespace(
        classification="VALID_BULLISH_CONSOLIDATION",
        direction="long",
        atr_contraction_ratio=0.2,
        bb_percentile=5.0,
        volume_ratio=0.2,
        median_range_contracted=True,
    )
    breakout = SimpleNamespace(confirmed=True, body_ratio=1.0, volume_ratio=3.0)
    retest = SimpleNamespace(successful=True, candle_confirmed=True)
    geometry = propose_geometry(
        direction="long",
        entry=110.0,
        retest_extreme=108.0,
        atr=1.0,
        consolidation_high=109.0,
        consolidation_low=108.0,
        invalidation=None,
        structural_target=120.0,
        params=_params(),
    )
    decision = score_setup(
        trend,
        consolidation,
        breakout,
        retest,
        geometry,
        params=_params(
            pattern_consolidation_boost=100.0,
            pattern_breakout_boost=100.0,
            pattern_retest_boost=100.0,
        ),
        pattern_rows={
            "15m": {"chp_bull_flag": 1.0, "cdl_bull_engulfing": 1.0},
            "5m": {"cdl_hammer": 1.0},
        },
    )
    setup_keys = (
        "trend_4h",
        "structure_1h",
        "consolidation_15m",
        "volatility_contraction",
        "volume_contraction",
        "pattern_consolidation_15m",
    )
    entry_keys = ("breakout_strength", "retest_quality", "confirm_5m")
    assert decision.setup_score == pytest.approx(SETUP_POINTS)
    assert decision.entry_score == pytest.approx(ENTRY_POINTS)
    assert sum(decision.components[key] for key in setup_keys) == pytest.approx(SETUP_POINTS)
    assert sum(decision.components[key] for key in entry_keys) == pytest.approx(ENTRY_POINTS)


def test_over_cap_rows_are_scaled_to_the_reported_total() -> None:
    decision = classify_score(
        setup_score=80,
        entry_score=39,
        gates={"trend": True},
        components={
            "trend_4h": 20.0,
            "structure_1h": 15.0,
            "consolidation_15m": 20.0,
            "volatility_contraction": 10.0,
            "volume_contraction": 5.0,
            "pattern_consolidation_15m": 10.0,
            "breakout_strength": 14.0,
            "retest_quality": 20.0,
            "confirm_5m": 5.0,
        },
    )
    assert decision.total_score == pytest.approx(100.0)
    assert sum(decision.components.values()) == pytest.approx(100.0)


def _reading(*, strength: float, aligned: bool) -> TrendReading:
    return TrendReading(
        state="TREND_UP",
        direction="long",
        strength=strength,
        structural_bias=1.0,
        last_bos_bars=2.0,
        last_choch_bars=40.0,
        swing_high=None,
        swing_low=None,
        support=108.0,
        resistance=112.0,
        aligned=aligned,
        invalidated=False,
    )


def test_watch_bucket_uses_the_watch_scale() -> None:
    held = _watch_scored(
        active=None,
        trend=_reading(strength=1.0, aligned=True),
        decision_time=None,
        symbol="BTCUSD",
    )
    assert held["score_bucket"] == "WATCH"
    assert held["score_maximum"] == WATCH_MAXIMUM
    assert held["total_score"] == pytest.approx(35.0)
    partial = _watch_scored(
        active=None,
        trend=_reading(strength=0.8, aligned=False),
        decision_time=None,
        symbol="BTCUSD",
    )
    assert partial["total_score"] == pytest.approx(23.5)
    assert partial["score_bucket"] == "REJECT"
    assert "consolidation_15m" not in partial["components"]


def test_baselines_and_report_cover_the_full_policy() -> None:
    frames = _frames()
    report = run_baselines(frames, _params(), include_mtf=False)
    assert set(report) >= {"full", "breakout_only", "breakout_retest", "breakout_retest_volatility"}
    metrics = performance_report(run_replay(frames, _params()).trades)
    assert metrics["trades"] == 1
    assert "equity" in metrics
    assert metrics["equity"]["max_drawdown"] >= 0.0
