"""Fast historical replay of the live trend-consolidation gates.

The command fetches a short Delta India window, replays the same state
machine the live agent uses, and writes trades, PnL, and gate-rejection
counts. It does not place orders.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from research.swinging.contract import BAR_SECONDS, RESOLUTIONS, SYMBOL
from research.swinging.data import FetchCandles, collect_series, series_path
from research.swinging.quality import normalize_ohlcv
from research.swinging.trend_consolidation_backtest import (
    embargo_bars,
    partition_trades,
    performance_report,
    run_ablation,
    run_replay,
    sealed_report,
)
from research.swinging.trend_consolidation_params import (
    ENTRY_POLICIES,
    TrendConsolidationParams,
    params_for_policy,
    resolve_params,
)

DEFAULT_ROOT = Path("data/swinging")
DEFAULT_REPORT = Path("data/swinging/reports/tcbr_sweep.json")
DEFAULT_DAYS = 90
SCORE_GRID = (55.0, 65.0, 75.0)
ADX_GRID = (18.0, 22.0)
RETEST_GRID = (True, False)
POLICY_GRID = ("full", "breakout_retest", "breakout_only")
BUNDLE_NAMES = (
    "live_full",
    "funnel_softer_rr",
    "funnel_extended_wait",
    "funnel_no_retest_soft",
    "funnel_breakout_only_score_65",
)
_OHLCV_KINDS = tuple((name, "ohlcv") for name in RESOLUTIONS)
_SERIES = _OHLCV_KINDS + (("5m", "funding"),)


def _quiet_replay_logs() -> None:
    """Drop per-bar transition logs so a 90-day replay stays fast.

    The state machine logs every transition at info. A full window emits
    thousands of those lines and the replay spends its time writing them.
    """
    logging.basicConfig(level=logging.WARNING, force=True)
    try:
        import structlog

        structlog.configure(
            wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING),
        )
    except (ImportError, TypeError):
        return


def _jsonable(value: Any) -> Any:
    """Convert report values into JSON-safe objects.

    Args:
        value: Nested report fragment.

    Returns:
        JSON-safe copy. Non-finite floats become ``None``.
    """
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (pd.Timestamp, datetime)):
        return pd.Timestamp(value).isoformat()
    if hasattr(value, "item") and callable(value.item):
        try:
            return _jsonable(value.item())
        except (TypeError, ValueError):
            return str(value)
    return value


def _as_utc(value: datetime | pd.Timestamp) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        return stamp.tz_localize("UTC")
    return stamp.tz_convert("UTC")


def _bump(counts: dict[str, int], key: str) -> None:
    text = key.strip()
    if not text:
        return
    counts[text] = counts.get(text, 0) + 1


def rejection_histogram(trades: pd.DataFrame | None) -> dict[str, Any]:
    """Count transition reasons and failed gates on unfilled setups.

    Args:
        trades: Replay rows. Simulated fills are omitted from the counts.

    Returns:
        Histograms and the number of setups that never became a trade.
    """
    reasons: dict[str, int] = {}
    failed: dict[str, int] = {}
    if trades is None or trades.empty:
        return {"transition_reasons": reasons, "failed_gates": failed, "unfilled_setups": 0}
    pending = trades
    if "simulated" in trades.columns:
        pending = trades.loc[trades["simulated"] != True]  # noqa: E712
    for row in pending.to_dict(orient="records"):
        for part in str(row.get("reasons") or "").split(","):
            _bump(reasons, part)
        for part in str(row.get("invalidation") or "").split(","):
            _bump(failed, part)
    return {
        "transition_reasons": reasons,
        "failed_gates": failed,
        "unfilled_setups": int(len(pending)),
    }


def entry_reject_counts(decisions: list[Mapping[str, Any]]) -> dict[str, int]:
    """Count live entry-policy rejects for replay decisions.

    Args:
        decisions: Decision objects produced by the replay.

    Returns:
        Counts keyed by reject reason. Accepted decisions use ``accepted``.
    """
    from agent.core.algorithmic_entry_policy import algorithmic_entry_reject

    counts: dict[str, int] = {}
    for decision in decisions:
        risk = decision.get("risk") if isinstance(decision.get("risk"), Mapping) else {}
        reason = algorithmic_entry_reject(
            decision_path=decision.get("decision_path"),
            signal=None if decision.get("signal") is None else str(decision.get("signal")),
            algo_score=decision.get("score"),
            invalidation=decision.get("invalidation"),
            entry_price=decision.get("entry"),
            stop_loss=None if risk is None else risk.get("stop_loss"),
            take_profit=None if risk is None else risk.get("take_profit"),
        )
        _bump(counts, reason or "accepted")
    return counts


def _stored_times(path: Path) -> pd.Series:
    if not path.is_file():
        return pd.Series(dtype="datetime64[ns, UTC]")
    frame = pd.read_parquet(path, columns=["time"])
    if frame.empty:
        return pd.Series(dtype="datetime64[ns, UTC]")
    return pd.to_datetime(frame["time"], utc=True)


def fetch_start_for_cache(
    path: Path,
    resolution: str,
    start: datetime,
    end: datetime,
) -> datetime | None:
    """Return the next bar to download, or ``None`` when the cache covers it.

    Args:
        path: Existing parquet path.
        resolution: Candle resolution used for the bar width.
        start: Requested window start.
        end: Requested window end.

    Returns:
        Fetch start. ``None`` means the stored series already covers the window.
    """
    start_ts = _as_utc(start)
    end_ts = _as_utc(end)
    bar = pd.Timedelta(seconds=BAR_SECONDS[resolution])
    times = _stored_times(path)
    if times.empty or times.min() > start_ts + bar:
        return start_ts.to_pydatetime()
    if times.max() + bar < end_ts:
        return (times.max() + bar).to_pydatetime()
    return None


def ensure_cache(
    root: Path | str,
    *,
    start: datetime,
    end: datetime,
    symbol: str = SYMBOL,
    fetcher: FetchCandles | None = None,
) -> dict[str, Any]:
    """Store OHLCV for the four timeframes and 5-minute funding.

    Args:
        root: Dataset root. Files land at ``{root}/{symbol}/{resolution}``.
        start: Window start.
        end: Window end.
        symbol: Instrument.
        fetcher: Optional candle fetch replacement. Tests pass this so the
            exchange is not called.

    Returns:
        One manifest per series. A covered cache is marked ``skipped``.
    """
    reports: dict[str, Any] = {}
    for resolution, kind in _SERIES:
        path = series_path(root, resolution, kind, symbol)
        begin = fetch_start_for_cache(path, resolution, start, end)
        label = f"{kind}_{resolution}"
        if begin is None:
            reports[label] = {"skipped": True, "path": str(path)}
            continue
        reports[label] = collect_series(
            root,
            resolution,
            kind,
            symbol=symbol,
            fetcher=fetcher,
            incremental=True,
            start=begin,
            end=end,
        )
        reports[label]["skipped"] = False
    return reports


def _slice_frame(frame: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    if frame.empty:
        return frame
    selected = frame.loc[(frame["time"] >= start) & (frame["time"] <= end)]
    return selected.reset_index(drop=True)


def load_window(
    root: Path | str,
    *,
    start: datetime,
    end: datetime,
    symbol: str = SYMBOL,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Load the cached window into replay frames.

    Args:
        root: Dataset root written by :func:`ensure_cache`.
        start: Window start.
        end: Window end.
        symbol: Instrument.

    Returns:
        OHLCV frames keyed by resolution, and the funding frame. A missing
        file becomes an empty frame.
    """
    start_ts = _as_utc(start)
    end_ts = _as_utc(end)
    frames: dict[str, pd.DataFrame] = {}
    for resolution in RESOLUTIONS:
        path = series_path(root, resolution, "ohlcv", symbol)
        if not path.is_file():
            frames[resolution] = normalize_ohlcv(pd.DataFrame())
            continue
        frames[resolution] = _slice_frame(normalize_ohlcv(pd.read_parquet(path)), start_ts, end_ts)
    funding_path = series_path(root, "5m", "funding", symbol)
    if not funding_path.is_file():
        funding = normalize_ohlcv(pd.DataFrame())
    else:
        funding = _slice_frame(normalize_ohlcv(pd.read_parquet(funding_path)), start_ts, end_ts)
    return frames, funding


def build_report(
    frames: Mapping[str, pd.DataFrame],
    funding: pd.DataFrame | None = None,
    params: TrendConsolidationParams | None = None,
) -> dict[str, Any]:
    """Replay one parameter set and summarize trades and rejections.

    Args:
        frames: OHLCV keyed by ``5m``, ``15m``, ``1h``, and ``4h``.
        funding: Optional funding candles.
        params: Thresholds. The live defaults are used when omitted.

    Returns:
        Performance, sealed-tail performance, state counts, and rejection
        histograms. The sealed numbers are not a license to retune.
    """
    resolved = params if params is not None else resolve_params()
    result = run_replay(frames, resolved, funding=funding)
    bar_count = int(len(frames.get("5m", pd.DataFrame())))
    sealed = sealed_report(result.trades, bar_count, resolved) if bar_count else {}
    return {
        "performance": performance_report(result.trades),
        "sealed": sealed,
        "state_counts": dict(result.state_counts),
        "data_issues": list(result.data_issues),
        "rejections": rejection_histogram(result.trades),
        "entry_rejects": entry_reject_counts(result.decisions),
        "decisions": len(result.decisions),
        "params": asdict(resolved),
    }


def rank_ablation(report: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Rank ablations by extra trades, then by expectancy.

    Args:
        report: Output of :func:`run_ablation`, including the ``full`` row.

    Returns:
        One row per disabled gate. Positive expectancy requires at least one
        trade.
    """
    full_trades = int(report.get("full", {}).get("trades") or 0)
    ranked: list[dict[str, Any]] = []
    for name, metrics in report.items():
        if name == "full":
            continue
        trades = int(metrics.get("trades") or 0)
        expectancy = float(metrics.get("expectancy") or 0.0)
        ranked.append(
            {
                "gate": name,
                "trades": trades,
                "extra_trades": trades - full_trades,
                "expectancy": expectancy,
                "expectancy_positive": trades > 0 and expectancy > 0.0,
            }
        )
    ranked.sort(key=lambda row: (row["extra_trades"], row["expectancy"]), reverse=True)
    return ranked


def grid_params(
    policy: str,
    score: float,
    adx: float,
    retest: bool,
) -> TrendConsolidationParams:
    """Build one grid cell without dropping below the watch floor.

    Args:
        policy: Entry policy name.
        score: Qualified-score floor.
        adx: Minimum ADX.
        retest: Whether the retest gate stays on.

    Returns:
        Parameters for that cell. The watch floor is lowered to the qualified
        score when the cell asks for a floor below 65.
    """
    params = params_for_policy(policy)
    return replace(
        params,
        min_total_score=float(score),
        watch_score=min(params.watch_score, float(score)),
        adx_min=float(adx),
        require_retest=bool(retest),
    )


def bundle_params(name: str) -> TrendConsolidationParams:
    """Return one multi-knob research bundle.

    Args:
        name: One of ``BUNDLE_NAMES``.

    Returns:
        Parameters for that experiment.

    Raises:
        ValueError: When ``name`` is unknown.
    """
    base = resolve_params()
    if name == "live_full":
        return base
    if name == "funnel_softer_rr":
        policy = params_for_policy("breakout_retest", base)
        return replace(
            policy,
            min_total_score=65.0,
            watch_score=65.0,
            min_risk_reward=1.5,
            require_candle_confirmation=False,
        )
    if name == "funnel_extended_wait":
        return replace(
            base,
            breakout_wait_bars=48,
            retest_observation_bars=16,
            retest_tolerance_atr=0.35,
        )
    if name == "funnel_no_retest_soft":
        return replace(
            base,
            require_retest=False,
            min_total_score=65.0,
            watch_score=65.0,
            min_risk_reward=1.5,
            require_candle_confirmation=False,
        )
    if name == "funnel_breakout_only_score_65":
        policy = params_for_policy("breakout_only", base)
        return replace(policy, min_total_score=65.0, watch_score=65.0)
    raise ValueError(f"unknown bundle: {name}")


def compact_metrics(
    frames: Mapping[str, pd.DataFrame],
    funding: pd.DataFrame | None,
    params: TrendConsolidationParams,
    *,
    bar_count: int,
) -> dict[str, Any]:
    """Replay once and return trade metrics plus the train split.

    Args:
        frames: OHLCV keyed by resolution.
        funding: Optional funding candles.
        params: Thresholds to replay.
        bar_count: Number of 5m bars in the window.

    Returns:
        Compact performance, train metrics, and funnel histogram slices.
    """
    result = run_replay(frames, params, funding=funding)
    parts = partition_trades(result.trades, bar_count, embargo_bars(params))
    perf = performance_report(result.trades)
    train = performance_report(parts["train"])
    sealed = sealed_report(result.trades, bar_count, params)
    rejections = rejection_histogram(result.trades)
    top_transition = sorted(
        rejections["transition_reasons"].items(),
        key=lambda item: item[1],
        reverse=True,
    )[:8]
    return {
        "trades": perf["trades"],
        "expectancy": perf["expectancy"],
        "win_rate": perf["win_rate"],
        "net_return": perf["net_return"],
        "profit_factor": perf["profit_factor"],
        "train_trades": train["trades"],
        "train_expectancy": train["expectancy"],
        "train_profit_factor": train["profit_factor"],
        "train_win_rate": train["win_rate"],
        "sealed_trades": sealed["trades"],
        "sealed_expectancy": sealed["expectancy"],
        "sealed_profit_factor": sealed["profit_factor"],
        "unfilled_setups": rejections["unfilled_setups"],
        "decisions": len(result.decisions),
        "top_transition_reasons": dict(top_transition),
        "failed_gates": dict(rejections["failed_gates"]),
        "state_counts": dict(result.state_counts),
    }


def rank_comparisons(rows: list[dict[str, Any]], *, id_key: str) -> list[dict[str, Any]]:
    """Sort comparison rows by train trades, then train expectancy.

    Args:
        rows: Policy or bundle metric dicts.
        id_key: Field name for the row label, for example ``policy`` or
            ``bundle``.

    Returns:
        Sorted copy. Rows with no train trades sink to the bottom.
    """
    ranked = list(rows)
    ranked.sort(
        key=lambda row: (
            int(row.get("train_trades") or 0),
            float(row.get("train_expectancy") or 0.0),
            int(row.get("trades") or 0),
        ),
        reverse=True,
    )
    for index, row in enumerate(ranked):
        row["rank"] = index + 1
        row["train_positive"] = bool(
            int(row.get("train_trades") or 0) > 0 and float(row.get("train_expectancy") or 0.0) > 0.0
        )
    return ranked


def run_policies(
    frames: Mapping[str, pd.DataFrame],
    funding: pd.DataFrame | None,
    *,
    bar_count: int,
) -> list[dict[str, Any]]:
    """Compare each entry policy on the same candles.

    Args:
        frames: OHLCV keyed by resolution.
        funding: Optional funding candles.
        bar_count: 5m bars in the replay window.

    Returns:
        One metrics dict per ``ENTRY_POLICIES`` value.
    """
    base = resolve_params()
    rows: list[dict[str, Any]] = []
    for policy in ENTRY_POLICIES:
        params = params_for_policy(policy, base)
        metrics = compact_metrics(frames, funding, params, bar_count=bar_count)
        rows.append({"policy": policy, **metrics})
    return rank_comparisons(rows, id_key="policy")


def run_bundles(
    frames: Mapping[str, pd.DataFrame],
    funding: pd.DataFrame | None,
    *,
    bar_count: int,
) -> list[dict[str, Any]]:
    """Replay predefined multi-parameter bundles.

    Args:
        frames: OHLCV keyed by resolution.
        funding: Optional funding candles.
        bar_count: 5m bars in the replay window.

    Returns:
        One metrics dict per ``BUNDLE_NAMES`` entry.
    """
    rows: list[dict[str, Any]] = []
    for name in BUNDLE_NAMES:
        metrics = compact_metrics(frames, funding, bundle_params(name), bar_count=bar_count)
        rows.append({"bundle": name, **metrics})
    return rank_comparisons(rows, id_key="bundle")


def run_viability(
    frames: Mapping[str, pd.DataFrame],
    funding: pd.DataFrame | None,
    *,
    bar_count: int,
) -> list[dict[str, Any]]:
    """Replay every viability profile with alternating gates and thresholds.

    Args:
        frames: OHLCV keyed by resolution.
        funding: Optional funding candles.
        bar_count: 5m bars in the replay window.

    Returns:
        Ranked viability rows with gate snapshots.
    """
    from research.swinging.trend_consolidation_viability import (
        _gate_snapshot,
        viability_profiles,
    )

    rows: list[dict[str, Any]] = []
    from research.swinging.trend_consolidation_promotion import annotate_promotion

    for name, factory in viability_profiles():
        params = factory()
        metrics = compact_metrics(frames, funding, params, bar_count=bar_count)
        row = {"profile": name, "gates": _gate_snapshot(params), **metrics}
        rows.append(annotate_promotion(row))
    return rank_comparisons(rows, id_key="profile")


def pick_best_viability(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Choose the best profile that passes promotion guardrails.

    Args:
        rows: Ranked viability output.

    Returns:
        The top promotable row, or ``None`` when none qualify.
    """
    from research.swinging.trend_consolidation_promotion import pick_promotable_profile

    return pick_promotable_profile(rows)


def promote_active_profile(row: Mapping[str, Any], report_path: Path) -> Path:
    """Write the promoted profile id for the live agent.

    Args:
        row: Best viability row.
        report_path: Sweep JSON path used for metadata.

    Returns:
        Path to ``active_profile.json``.
    """
    destination = Path("data/swinging/active_profile.json")
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "profile": row["profile"],
        "promoted_at": datetime.now(timezone.utc).isoformat(),
        "source_report": str(report_path),
        "train_trades": row.get("train_trades"),
        "train_expectancy": row.get("train_expectancy"),
        "trades": row.get("trades"),
        "expectancy": row.get("expectancy"),
        "gates": row.get("gates"),
        "train_positive": row.get("train_positive"),
    }
    destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return destination


def clear_promoted_profile(*, reason: str, report_path: Path | None = None) -> None:
    """Remove the live promoted profile so the agent falls back to registry defaults.

    Args:
        reason: Stored in the removal note when the file is rewritten.
        report_path: Optional sweep JSON path for metadata.
    """
    destination = Path("data/swinging/active_profile.json")
    if not destination.is_file():
        return
    note = {
        "profile": None,
        "demoted_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
    }
    if report_path is not None:
        note["source_report"] = str(report_path)
    destination.write_text(json.dumps(note, indent=2), encoding="utf-8")


def run_grid(
    frames: Mapping[str, pd.DataFrame],
    funding: pd.DataFrame | None = None,
) -> list[dict[str, Any]]:
    """Replay the small score, ADX, retest, and policy grid.

    Args:
        frames: OHLCV keyed by resolution.
        funding: Optional funding candles.

    Returns:
        One compact performance row per cell.
    """
    rows: list[dict[str, Any]] = []
    for policy in POLICY_GRID:
        for score in SCORE_GRID:
            for adx in ADX_GRID:
                for retest in RETEST_GRID:
                    params = grid_params(policy, score, adx, retest)
                    metrics = performance_report(
                        run_replay(frames, params, funding=funding).trades
                    )
                    rows.append(
                        {
                            "entry_policy": policy,
                            "min_total_score": score,
                            "adx_min": adx,
                            "require_retest": retest,
                            "trades": metrics["trades"],
                            "expectancy": metrics["expectancy"],
                            "win_rate": metrics["win_rate"],
                            "profit_factor": metrics["profit_factor"],
                            "net_return": metrics["net_return"],
                        }
                    )
    return rows


def _window(days: int, end: datetime | None = None) -> tuple[datetime, datetime]:
    finish = end or datetime.now(timezone.utc)
    if finish.tzinfo is None:
        finish = finish.replace(tzinfo=timezone.utc)
    return finish - timedelta(days=days), finish


def main(argv: list[str] | None = None) -> int:
    """Fetch a short Delta window, replay it, and write the JSON report.

    Args:
        argv: Optional argument vector. Defaults to ``sys.argv``.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(
        description="Replay trend-consolidation gates on recent Delta candles.",
    )
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--symbol", default=SYMBOL)
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--output", default=str(DEFAULT_REPORT))
    parser.add_argument("--ablate", action="store_true", help="Disable one gate at a time.")
    parser.add_argument("--grid", action="store_true", help="Run the small parameter grid.")
    parser.add_argument(
        "--policies",
        action="store_true",
        help="Compare ENTRY_POLICIES with train-split metrics.",
    )
    parser.add_argument(
        "--bundles",
        action="store_true",
        help="Replay multi-knob research bundles.",
    )
    parser.add_argument(
        "--compare-only",
        action="store_true",
        help="Skip the heavy default replay report (use with --policies/--bundles).",
    )
    parser.add_argument(
        "--viability",
        action="store_true",
        help="Replay alternate gate and threshold profiles.",
    )
    parser.add_argument(
        "--apply-best",
        action="store_true",
        help="Promote the top viability profile for the live agent.",
    )
    args = parser.parse_args(argv)
    if args.days < 1:
        raise SystemExit("days must be positive")
    _quiet_replay_logs()
    start, end = _window(args.days)
    root = Path(args.root)
    fetch = ensure_cache(root, start=start, end=end, symbol=args.symbol)
    frames, funding = load_window(root, start=start, end=end, symbol=args.symbol)
    bar_count = int(len(frames.get("5m", pd.DataFrame())))
    report: dict[str, Any] = {
        "symbol": args.symbol,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "bars": {name: int(len(frame)) for name, frame in frames.items()},
        "fetch": fetch,
    }
    if not args.compare_only:
        report["replay"] = build_report(frames, funding)
    else:
        report["baseline"] = compact_metrics(
            frames,
            funding,
            resolve_params(),
            bar_count=bar_count,
        )
    if args.ablate:
        ablation = run_ablation(frames, funding=funding)
        report["ablation"] = ablation
        report["ablation_rank"] = rank_ablation(ablation)
    if args.grid:
        report["grid"] = run_grid(frames, funding)
    if args.policies:
        report["policies"] = run_policies(frames, funding, bar_count=bar_count)
    if args.bundles:
        report["bundles"] = run_bundles(frames, funding, bar_count=bar_count)
    if args.viability or args.apply_best:
        report["viability"] = run_viability(frames, funding, bar_count=bar_count)
        report["best_viability"] = pick_best_viability(report["viability"])
        report["promotion_criteria"] = {
            "min_train_trades": 30,
            "min_train_expectancy": 0.0,
            "min_train_profit_factor": 1.15,
            "min_sealed_trades_for_sealed_check": 5,
        }
    if args.apply_best:
        output_path = Path(args.output)
        best = report.get("best_viability")
        if best:
            promoted = promote_active_profile(best, output_path)
            report["promoted_profile_path"] = str(promoted)
            report["promotion_applied"] = True
        else:
            clear_promoted_profile(
                reason="no viability profile passed train/sealed promotion gates",
                report_path=output_path,
            )
            report["promotion_applied"] = False
            report["promotion_refused"] = (
                "No profile met train trades (>=30), positive train expectancy, "
                "train profit factor (>1.15), and sealed sanity."
            )
    payload = _jsonable(report)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
