"""Offline trend-consolidation sweep report. No exchange calls."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from research.swinging.contract import SYMBOL
from research.swinging.data import series_path
from research.swinging.trend_consolidation_sweep import (
    BUNDLE_NAMES,
    build_report,
    bundle_params,
    compact_metrics,
    ensure_cache,
    entry_reject_counts,
    fetch_start_for_cache,
    grid_params,
    rank_ablation,
    rank_comparisons,
    rejection_histogram,
)
from tests.unit.swinging_fixtures import make_ohlcv


def _frames() -> dict[str, pd.DataFrame]:
    return {
        "5m": make_ohlcv(48, freq="5min"),
        "15m": make_ohlcv(32, freq="15min"),
        "1h": make_ohlcv(24, freq="1h"),
        "4h": make_ohlcv(16, freq="4h"),
    }


def test_report_on_synthetic_frames_has_state_histogram() -> None:
    report = build_report(_frames(), funding=pd.DataFrame())
    assert report["performance"]["trades"] == 0
    assert report["state_counts"]
    assert sum(report["state_counts"].values()) > 0


def test_rejection_histogram_counts_failed_gate() -> None:
    trades = pd.DataFrame(
        [
            {
                "simulated": False,
                "reasons": "trend_confirmed,gates_failed",
                "invalidation": "require_retest",
            },
            {
                "simulated": True,
                "reasons": "entry_qualified",
                "invalidation": "",
            },
        ]
    )
    histogram = rejection_histogram(trades)
    assert histogram["failed_gates"]["require_retest"] == 1
    assert histogram["transition_reasons"]["gates_failed"] == 1
    assert "entry_qualified" not in histogram["transition_reasons"]
    assert histogram["unfilled_setups"] == 1


def test_entry_reject_counts_low_score() -> None:
    counts = entry_reject_counts(
        [
            {
                "decision_path": "trend_consolidation",
                "signal": "BUY",
                "score": 10.0,
                "invalidation": [],
                "entry": 100.0,
                "risk": {"stop_loss": 90.0, "take_profit": 120.0},
            }
        ]
    )
    assert counts["below_algorithmic_threshold"] == 1


def test_rank_ablation_orders_extra_trades() -> None:
    ranked = rank_ablation(
        {
            "full": {"trades": 0, "expectancy": 0.0},
            "require_retest": {"trades": 4, "expectancy": 0.01},
            "require_bollinger": {"trades": 1, "expectancy": -0.02},
        }
    )
    assert ranked[0]["gate"] == "require_retest"
    assert ranked[0]["extra_trades"] == 4
    assert ranked[0]["expectancy_positive"] is True
    assert ranked[1]["expectancy_positive"] is False


def test_grid_lowers_watch_floor_with_score() -> None:
    params = grid_params("full", 55.0, 18.0, False)
    assert params.min_total_score == 55.0
    assert params.watch_score == 55.0
    assert params.adx_min == 18.0
    assert params.require_retest is False


def test_bundle_params_cover_known_names() -> None:
    for name in BUNDLE_NAMES:
        params = bundle_params(name)
        assert params.min_total_score >= 55.0


def test_compact_metrics_on_synthetic_frames() -> None:
    frames = {
        "5m": make_ohlcv(48, freq="5min"),
        "15m": make_ohlcv(32, freq="15min"),
        "1h": make_ohlcv(24, freq="1h"),
        "4h": make_ohlcv(16, freq="4h"),
    }
    from research.swinging.trend_consolidation_params import resolve_params

    metrics = compact_metrics(frames, pd.DataFrame(), resolve_params(), bar_count=48)
    assert metrics["trades"] == 0
    assert "state_counts" in metrics


def test_rank_comparisons_prefers_train_trades() -> None:
    ranked = rank_comparisons(
        [
            {"policy": "a", "train_trades": 0, "train_expectancy": 0.0, "trades": 0},
            {"policy": "b", "train_trades": 2, "train_expectancy": 0.01, "trades": 2},
        ],
        id_key="policy",
    )
    assert ranked[0]["policy"] == "b"
    assert ranked[0]["train_positive"] is True


def test_cache_skips_fetch_when_window_is_covered(tmp_path) -> None:
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    end = datetime(2024, 1, 1, 0, 30, tzinfo=timezone.utc)
    calls: list[str] = []

    def fetcher(symbol, resolution, start_ts, end_ts, base_url):
        calls.append(f"{symbol}:{resolution}")
        freq = {"5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h"}[resolution]
        frame = make_ohlcv(8, freq=freq, start="2024-01-01")
        frame["time"] = pd.to_datetime(frame["time"], utc=True)
        opened = pd.to_datetime(start_ts, unit="s", utc=True)
        closed = pd.to_datetime(end_ts, unit="s", utc=True)
        selected = frame.loc[(frame["time"] >= opened) & (frame["time"] < closed)]
        return selected.reset_index(drop=True)

    first = ensure_cache(tmp_path, start=start, end=end, symbol=SYMBOL, fetcher=fetcher)
    assert calls
    assert first["ohlcv_5m"]["skipped"] is False
    covered = fetch_start_for_cache(
        series_path(tmp_path, "5m", "ohlcv", SYMBOL),
        "5m",
        start,
        end,
    )
    assert covered is None
    calls.clear()
    second = ensure_cache(tmp_path, start=start, end=end, symbol=SYMBOL, fetcher=fetcher)
    assert calls == []
    assert second["funding_5m"]["skipped"] is True
